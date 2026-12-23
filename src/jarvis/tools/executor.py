"""Async NON_BLOCKING tool executor enforcing security policy, confirmations, and audits."""

from __future__ import annotations

import asyncio
import time
from uuid import uuid4

from pydantic import ValidationError

from jarvis.config.logging_setup import get_logger
from jarvis.core.event_bus import EventBus
from jarvis.core.events import ToolCallRequestedEvent, ToolResultEvent
from jarvis.security.audit_logger import AuditLogger, sanitize_arguments
from jarvis.security.confirmation import ConfirmationBroker
from jarvis.security.policy_engine import SecurityPolicyEngine
from jarvis.security.tiers import PolicyAction, RiskTier
from jarvis.tools.base import ToolCallPayload, ToolResult, ToolResultPayload
from jarvis.tools.registry import ToolRegistry

logger = get_logger("jarvis.tools.executor")


class ToolExecutor:
    """Executes Gemini Live function calls concurrently through security guardrails."""

    def __init__(
        self,
        registry: ToolRegistry,
        policy_engine: SecurityPolicyEngine,
        confirmation_broker: ConfirmationBroker,
        audit_logger: AuditLogger,
        event_bus: EventBus,
        session_id: str | None = None,
    ) -> None:
        self._registry = registry
        self._policy = policy_engine
        self._confirmations = confirmation_broker
        self._audit = audit_logger
        self._bus = event_bus
        self._session_id = session_id or uuid4().hex[:12]

    @property
    def session_id(self) -> str:
        """Current session identifier written to audit_log."""
        return self._session_id

    @session_id.setter
    def session_id(self, value: str) -> None:
        self._session_id = value

    async def execute_batch(self, calls: list[ToolCallPayload]) -> list[ToolResultPayload]:
        """Execute one or more tool calls concurrently and return Gemini responses."""
        if not calls:
            return []
        tasks = [self._execute_one(call) for call in calls]
        return list(await asyncio.gather(*tasks))

    async def _execute_one(self, call: ToolCallPayload) -> ToolResultPayload:
        start = time.monotonic()
        tool = self._registry.get(call.name)
        raw_args = dict(call.args or {})

        if tool is None:
            msg = f"Unknown tool '{call.name}'."
            self._audit.record(
                session_id=self._session_id,
                tool_name=call.name,
                arguments=raw_args,
                risk_tier=RiskTier.RESTRICTED.value,
                decision="denied_unknown",
                channel="policy",
                outcome=msg,
                duration_ms=(time.monotonic() - start) * 1000.0,
            )
            await self._bus.publish(
                ToolResultEvent(
                    call_id=call.call_id,
                    tool_name=call.name,
                    success=False,
                    summary=msg,
                    source="tools.executor",
                )
            )
            return ToolResultPayload(call_id=call.call_id, name=call.name, response={"error": msg})

        try:
            validated_args = tool.args_schema.model_validate(raw_args)
        except ValidationError as exc:
            msg = f"Invalid arguments for '{tool.name}': {exc.errors()}"
            self._audit.record(
                session_id=self._session_id,
                tool_name=tool.name,
                arguments=raw_args,
                risk_tier=tool.risk_tier.value,
                decision="invalid_args",
                channel="validation",
                outcome=msg,
                duration_ms=(time.monotonic() - start) * 1000.0,
            )
            await self._bus.publish(
                ToolResultEvent(
                    call_id=call.call_id,
                    tool_name=tool.name,
                    success=False,
                    summary=msg,
                    source="tools.executor",
                )
            )
            return ToolResultPayload(call_id=call.call_id, name=tool.name, response={"error": msg})

        summary = tool.summarize_call(validated_args)
        effective_tier = tool.effective_risk_tier(validated_args)
        extra_paths = tool.extra_path_values(validated_args)
        custom_denial = tool.validate_safety(validated_args)
        decision = self._policy.evaluate(
            tool_name=tool.name,
            base_tier=effective_tier,
            arguments=validated_args.model_dump(),
            path_keys=tool.path_arg_names,
            shell_keys=tool.shell_arg_names,
            requires_opt_in_key=tool.requires_opt_in_key,
            summary=summary,
            extra_paths=extra_paths,
            custom_denial=custom_denial,
        )

        await self._bus.publish(
            ToolCallRequestedEvent(
                call_id=call.call_id,
                tool_name=tool.name,
                arguments=validated_args.model_dump(),
                risk_tier=decision.tier.value,
                source="tools.executor",
            )
        )

        if decision.action == PolicyAction.DENY:
            self._audit.record(
                session_id=self._session_id,
                tool_name=tool.name,
                arguments=raw_args,
                risk_tier=decision.tier.value,
                decision="denied_policy",
                channel="policy",
                outcome=decision.reason,
                duration_ms=(time.monotonic() - start) * 1000.0,
            )
            await self._bus.publish(
                ToolResultEvent(
                    call_id=call.call_id,
                    tool_name=tool.name,
                    success=False,
                    summary=decision.reason,
                    source="tools.executor",
                )
            )
            return ToolResultPayload(
                call_id=call.call_id,
                name=tool.name,
                response={"error": decision.reason, "blocked_by_policy": True},
            )

        approval_channel = "auto"
        if decision.action == PolicyAction.REQUIRE_CONFIRMATION:
            approved, channel = await self._confirmations.request_confirmation(
                tool_name=tool.name,
                summary=decision.summary,
                risk_tier=decision.tier,
                arguments=sanitize_arguments(raw_args),
            )
            approval_channel = channel
            if not approved:
                deny_decision = "denied_timeout" if channel == "timeout" else "denied_user"
                msg = f"Action '{tool.name}' was not approved ({channel})."
                self._audit.record(
                    session_id=self._session_id,
                    tool_name=tool.name,
                    arguments=raw_args,
                    risk_tier=decision.tier.value,
                    decision=deny_decision,
                    channel=channel,
                    outcome=msg,
                    duration_ms=(time.monotonic() - start) * 1000.0,
                )
                await self._bus.publish(
                    ToolResultEvent(
                        call_id=call.call_id,
                        tool_name=tool.name,
                        success=False,
                        summary=msg,
                        source="tools.executor",
                    )
                )
                return ToolResultPayload(
                    call_id=call.call_id,
                    name=tool.name,
                    response={"error": msg, "approved": False},
                )

        try:
            async with asyncio.timeout(tool.timeout_seconds):
                result = await tool.execute(validated_args)
        except TimeoutError:
            result = ToolResult(
                success=False,
                error=f"Tool '{tool.name}' timed out after {tool.timeout_seconds}s.",
            )
        except Exception as exc:
            logger.exception("tool_execution_failed", tool_name=tool.name)
            result = ToolResult(success=False, error=f"Tool '{tool.name}' failed: {exc}")

        duration_ms = (time.monotonic() - start) * 1000.0
        outcome_text = "ok" if result.success else (result.error or "failed")
        self._audit.record(
            session_id=self._session_id,
            tool_name=tool.name,
            arguments=raw_args,
            risk_tier=decision.tier.value,
            decision="allowed",
            channel=approval_channel,
            outcome=outcome_text,
            duration_ms=duration_ms,
        )
        await self._bus.publish(
            ToolResultEvent(
                call_id=call.call_id,
                tool_name=tool.name,
                success=result.success,
                summary=outcome_text,
                source="tools.executor",
            )
        )
        return ToolResultPayload(
            call_id=call.call_id,
            name=tool.name,
            response=result.to_response_dict(),
        )
