mod audio;
mod sys_win;
mod text;

use pyo3::prelude::*;

#[pymodule]
fn jarvis_core_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    // Audio DSP & ring buffer
    m.add_function(wrap_pyfunction!(audio::downmix_to_mono_int16_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(audio::compute_rms_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(audio::resample_pcm16_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(audio::apply_fade_out_bytes, m)?)?;
    m.add_class::<audio::RustPCMByteRingBuffer>()?;

    // Windows system telemetry, windows, audio endpoint volume & power
    m.add_function(wrap_pyfunction!(sys_win::get_system_status_fast, m)?)?;
    m.add_function(wrap_pyfunction!(sys_win::list_running_windows_fast, m)?)?;
    m.add_function(wrap_pyfunction!(sys_win::get_volume_fast, m)?)?;
    m.add_function(wrap_pyfunction!(sys_win::set_volume_fast, m)?)?;
    m.add_function(wrap_pyfunction!(sys_win::set_mute_fast, m)?)?;
    m.add_function(wrap_pyfunction!(sys_win::lock_workstation_fast, m)?)?;
    m.add_function(wrap_pyfunction!(sys_win::suspend_system_fast, m)?)?;

    // Text processing: Tanglish, grounding & RAG chunking
    m.add_function(wrap_pyfunction!(text::contains_tamil_fast, m)?)?;
    m.add_function(wrap_pyfunction!(text::tamil_to_tanglish_fast, m)?)?;
    m.add_function(wrap_pyfunction!(text::has_action_claim_fast, m)?)?;
    m.add_function(wrap_pyfunction!(text::has_failure_ack_fast, m)?)?;
    m.add_function(wrap_pyfunction!(text::chunk_text_fast, m)?)?;
    Ok(())
}
