use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::sync::Mutex;

const DETACH_THRESHOLD_BYTES: usize = 4096;

#[inline]
fn validate_even_pcm(len: usize) -> PyResult<()> {
    if len % 2 != 0 {
        return Err(PyValueError::new_err(format!(
            "PCM16 byte buffer length must be even, got {len}"
        )));
    }
    Ok(())
}

#[inline]
fn clamp_round_i16_f32(val: f32) -> i16 {
    val.round_ties_even().clamp(-32768.0, 32767.0) as i16
}

#[inline]
fn clamp_round_i16_f64(val: f64) -> i16 {
    val.round_ties_even().clamp(-32768.0, 32767.0) as i16
}

fn downmix_to_mono_i16(pcm_bytes: &[u8], channels: i64) -> Vec<i16> {
    let total_samples = pcm_bytes.len() / 2;
    if total_samples == 0 {
        return Vec::new();
    }
    let ch = if channels <= 1 { 1usize } else { channels as usize };
    if ch == 1 {
        let mut out = Vec::with_capacity(total_samples);
        for chunk in pcm_bytes.chunks_exact(2) {
            out.push(i16::from_le_bytes([chunk[0], chunk[1]]));
        }
        return out;
    }

    let frames = total_samples / ch;
    let inv_ch = 1.0_f32 / (ch as f32);
    let mut out = Vec::with_capacity(frames);
    let frame_bytes = ch * 2;
    for frame in pcm_bytes[..frames * frame_bytes].chunks_exact(frame_bytes) {
        let mut acc = 0.0_f32;
        for sample in frame.chunks_exact(2) {
            acc += i16::from_le_bytes([sample[0], sample[1]]) as f32;
        }
        out.push(clamp_round_i16_f32(acc * inv_ch));
    }
    out
}

fn downmix_bytes_impl(pcm_bytes: &[u8], channels: i64) -> Vec<u8> {
    if pcm_bytes.is_empty() {
        return Vec::new();
    }
    if channels <= 1 {
        return pcm_bytes.to_vec();
    }
    let mono = downmix_to_mono_i16(pcm_bytes, channels);
    let mut out = Vec::with_capacity(mono.len() * 2);
    for s in mono {
        out.extend_from_slice(&s.to_le_bytes());
    }
    out
}

fn compute_rms_impl(pcm_bytes: &[u8]) -> f64 {
    let count = pcm_bytes.len() / 2;
    if count == 0 {
        return 0.0;
    }
    let mut sum_sq = 0.0_f64;
    for chunk in pcm_bytes.chunks_exact(2) {
        let s = i16::from_le_bytes([chunk[0], chunk[1]]) as f64;
        sum_sq += s * s;
    }
    let rms = (sum_sq / (count as f64)).sqrt() / 32768.0;
    rms.clamp(0.0, 1.0)
}

fn convolve_same_box(signal: &[f32], taps: usize) -> Vec<f32> {
    let n = signal.len();
    let out_len = n.max(taps);
    let min_len = n.min(taps);
    let offset = (min_len - 1) / 2;
    let inv_taps = 1.0_f64 / (taps as f64);

    // Prefix sums handle arbitrary (n, taps) in O(n + taps) with exact zero-padding semantics
    // matching numpy.convolve(signal, ones(taps)/taps, mode="same").
    let mut prefix = Vec::with_capacity(n + 1);
    prefix.push(0.0_f64);
    let mut running = 0.0_f64;
    for &x in signal {
        running += x as f64;
        prefix.push(running);
    }

    let mut out = Vec::with_capacity(out_len);
    for i in 0..out_len {
        let k = i + offset;
        let hi_excl = (k + 1).min(n);
        let lo_incl = (k + 1).saturating_sub(taps);
        let sum = if lo_incl < hi_excl {
            prefix[hi_excl] - prefix[lo_incl]
        } else {
            0.0
        };
        out.push((sum * inv_taps) as f32);
    }
    out
}

fn resample_impl(pcm_bytes: &[u8], src_rate: i64, dst_rate: i64, channels: i64) -> Vec<u8> {
    if src_rate == dst_rate && channels <= 1 {
        return pcm_bytes.to_vec();
    }
    let mono = downmix_to_mono_i16(pcm_bytes, channels);
    if mono.is_empty() {
        return Vec::new();
    }
    if src_rate == dst_rate {
        let mut out = Vec::with_capacity(mono.len() * 2);
        for s in mono {
            out.extend_from_slice(&s.to_le_bytes());
        }
        return out;
    }

    let mut signal: Vec<f32> = mono.into_iter().map(|s| s as f32).collect();
    if src_rate >= dst_rate.saturating_mul(2) && signal.len() >= 4 {
        let taps = (src_rate / dst_rate).max(2) as usize;
        signal = convolve_same_box(&signal, taps);
    }

    let src_len = signal.len();
    let dst_len = ((src_len as f64) * (dst_rate as f64) / (src_rate as f64))
        .round_ties_even()
        .max(1.0) as usize;
    let step = (src_rate as f64) / (dst_rate as f64);
    let max_idx = (src_len - 1) as f64;

    let mut out = Vec::with_capacity(dst_len * 2);
    for i in 0..dst_len {
        let pos = ((i as f64) * step).clamp(0.0, max_idx);
        let lo = pos.floor() as usize;
        let hi = (lo + 1).min(src_len - 1);
        let frac = pos - (lo as f64);
        let a = signal[lo] as f64;
        let b = signal[hi] as f64;
        let sample = clamp_round_i16_f64(a + (b - a) * frac);
        out.extend_from_slice(&sample.to_le_bytes());
    }
    out
}

fn fade_out_in_place_pcm16(buf: &mut [u8]) {
    let n = buf.len() / 2;
    if n <= 1 {
        return;
    }
    let denom = (n - 1) as f32;
    for (i, chunk) in buf.chunks_exact_mut(2).enumerate() {
        let s = i16::from_le_bytes([chunk[0], chunk[1]]) as f32;
        let ramp = 1.0_f32 - (i as f32) / denom;
        let faded = clamp_round_i16_f32(s * ramp).to_le_bytes();
        chunk[0] = faded[0];
        chunk[1] = faded[1];
    }
}

fn fade_out_bytes_impl(pcm_bytes: &[u8]) -> Vec<u8> {
    if pcm_bytes.is_empty() {
        return Vec::new();
    }
    let mut out = pcm_bytes.to_vec();
    fade_out_in_place_pcm16(&mut out);
    out
}

#[pyfunction]
#[pyo3(signature = (pcm_bytes, channels))]
pub fn downmix_to_mono_int16_bytes<'py>(
    py: Python<'py>,
    pcm_bytes: &[u8],
    channels: i64,
) -> PyResult<Bound<'py, PyBytes>> {
    validate_even_pcm(pcm_bytes.len())?;
    let out = if pcm_bytes.len() >= DETACH_THRESHOLD_BYTES {
        py.detach(|| downmix_bytes_impl(pcm_bytes, channels))
    } else {
        downmix_bytes_impl(pcm_bytes, channels)
    };
    Ok(PyBytes::new(py, &out))
}

#[pyfunction]
#[pyo3(signature = (pcm_bytes))]
pub fn compute_rms_bytes(py: Python<'_>, pcm_bytes: &[u8]) -> PyResult<f64> {
    if pcm_bytes.is_empty() {
        return Ok(0.0);
    }
    validate_even_pcm(pcm_bytes.len())?;
    let rms = if pcm_bytes.len() >= DETACH_THRESHOLD_BYTES {
        py.detach(|| compute_rms_impl(pcm_bytes))
    } else {
        compute_rms_impl(pcm_bytes)
    };
    Ok(rms)
}

#[pyfunction]
#[pyo3(signature = (pcm_bytes, src_rate, dst_rate, channels=1))]
pub fn resample_pcm16_bytes<'py>(
    py: Python<'py>,
    pcm_bytes: &[u8],
    src_rate: i64,
    dst_rate: i64,
    channels: i64,
) -> PyResult<Bound<'py, PyBytes>> {
    if src_rate <= 0 || dst_rate <= 0 {
        return Err(PyValueError::new_err(format!(
            "Sample rates must be positive, got {src_rate} -> {dst_rate}"
        )));
    }
    if pcm_bytes.is_empty() {
        return Ok(PyBytes::new(py, &[]));
    }
    validate_even_pcm(pcm_bytes.len())?;
    let out = if pcm_bytes.len() >= DETACH_THRESHOLD_BYTES {
        py.detach(|| resample_impl(pcm_bytes, src_rate, dst_rate, channels))
    } else {
        resample_impl(pcm_bytes, src_rate, dst_rate, channels)
    };
    Ok(PyBytes::new(py, &out))
}

#[pyfunction]
#[pyo3(signature = (pcm_bytes))]
pub fn apply_fade_out_bytes<'py>(
    py: Python<'py>,
    pcm_bytes: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    if pcm_bytes.is_empty() {
        return Ok(PyBytes::new(py, &[]));
    }
    validate_even_pcm(pcm_bytes.len())?;
    let out = if pcm_bytes.len() >= DETACH_THRESHOLD_BYTES {
        py.detach(|| fade_out_bytes_impl(pcm_bytes))
    } else {
        fade_out_bytes_impl(pcm_bytes)
    };
    Ok(PyBytes::new(py, &out))
}

struct RingState {
    buf: Vec<u8>,
    read_pos: usize,
    write_pos: usize,
    size: usize,
    primed: bool,
    eos: bool,
    overflow_count: usize,
    underrun_count: usize,
}

impl RingState {
    fn pop_into(&mut self, count: usize, capacity: usize, dst: &mut [u8]) {
        let first = count.min(capacity - self.read_pos);
        dst[..first].copy_from_slice(&self.buf[self.read_pos..self.read_pos + first]);
        let remaining = count - first;
        if remaining > 0 {
            dst[first..count].copy_from_slice(&self.buf[..remaining]);
        }
        self.read_pos = (self.read_pos + count) % capacity;
        self.size -= count;
    }
}

#[pyclass(name = "RustPCMByteRingBuffer")]
pub struct RustPCMByteRingBuffer {
    sample_width: usize,
    capacity: usize,
    prebuffer: usize,
    fade_out_bytes: usize,
    state: Mutex<RingState>,
}

impl RustPCMByteRingBuffer {
    #[inline]
    fn lock_state(&self) -> std::sync::MutexGuard<'_, RingState> {
        self.state.lock().unwrap_or_else(|err| err.into_inner())
    }
}

#[pymethods]
impl RustPCMByteRingBuffer {
    #[new]
    #[pyo3(signature = (capacity_bytes, prebuffer_bytes=0, fade_out_bytes=0, sample_width_bytes=2))]
    fn new(
        capacity_bytes: isize,
        prebuffer_bytes: isize,
        fade_out_bytes: isize,
        sample_width_bytes: isize,
    ) -> PyResult<Self> {
        if sample_width_bytes <= 0 {
            return Err(PyValueError::new_err(
                "sample_width_bytes must be positive",
            ));
        }
        let aligned_cap = (capacity_bytes / sample_width_bytes) * sample_width_bytes;
        if aligned_cap <= 0 {
            return Err(PyValueError::new_err(
                "capacity_bytes must hold at least one sample",
            ));
        }
        let sw = sample_width_bytes as usize;
        let cap = aligned_cap as usize;
        let prebuf = prebuffer_bytes.clamp(0, aligned_cap) as usize;
        let fade = ((fade_out_bytes.clamp(0, aligned_cap) / sample_width_bytes)
            * sample_width_bytes) as usize;

        Ok(Self {
            sample_width: sw,
            capacity: cap,
            prebuffer: prebuf,
            fade_out_bytes: fade,
            state: Mutex::new(RingState {
                buf: vec![0u8; cap],
                read_pos: 0,
                write_pos: 0,
                size: 0,
                primed: prebuf == 0,
                eos: false,
                overflow_count: 0,
                underrun_count: 0,
            }),
        })
    }

    #[getter]
    fn capacity_bytes(&self) -> usize {
        self.capacity
    }

    #[getter]
    fn available_bytes(&self) -> usize {
        self.lock_state().size
    }

    #[getter]
    fn overflow_count(&self) -> usize {
        self.lock_state().overflow_count
    }

    #[getter]
    fn underrun_count(&self) -> usize {
        self.lock_state().underrun_count
    }

    #[getter]
    fn is_primed(&self) -> bool {
        self.lock_state().primed
    }

    fn mark_end_of_stream(&self) {
        let mut st = self.lock_state();
        st.eos = true;
        if st.size > 0 {
            st.primed = true;
        }
    }

    fn write(&self, data: &[u8]) -> usize {
        if data.is_empty() {
            return 0;
        }
        let aligned_len = (data.len() / self.sample_width) * self.sample_width;
        if aligned_len == 0 {
            return 0;
        }
        let payload = &data[..aligned_len];
        let mut st = self.lock_state();
        st.eos = false;

        if aligned_len >= self.capacity {
            let dropped = st.size + (aligned_len - self.capacity);
            st.overflow_count += dropped;
            let tail = &payload[aligned_len - self.capacity..];
            st.buf.copy_from_slice(tail);
            st.read_pos = 0;
            st.write_pos = 0;
            st.size = self.capacity;
            st.primed = true;
            return self.capacity;
        }

        let new_size = st.size + aligned_len;
        if new_size > self.capacity {
            let overflow = new_size - self.capacity;
            st.read_pos = (st.read_pos + overflow) % self.capacity;
            st.size -= overflow;
            st.overflow_count += overflow;
        }

        let first = aligned_len.min(self.capacity - st.write_pos);
        let wp = st.write_pos;
        st.buf[wp..wp + first].copy_from_slice(&payload[..first]);
        let remaining = aligned_len - first;
        if remaining > 0 {
            st.buf[..remaining].copy_from_slice(&payload[first..]);
        }
        st.write_pos = (st.write_pos + aligned_len) % self.capacity;
        st.size += aligned_len;

        if st.size >= self.prebuffer {
            st.primed = true;
        }
        aligned_len
    }

    fn read<'py>(&self, py: Python<'py>, num_bytes: isize) -> (Bound<'py, PyBytes>, bool) {
        if num_bytes <= 0 {
            return (PyBytes::new(py, &[]), false);
        }
        let req = num_bytes as usize;
        let mut out = vec![0u8; req];
        let underrun;

        {
            let mut st = self.lock_state();
            if !st.primed {
                if st.eos && st.size > 0 {
                    st.primed = true;
                } else {
                    return (PyBytes::new(py, &out), false);
                }
            }

            if st.size == 0 {
                underrun = !st.eos;
                if underrun {
                    st.underrun_count += 1;
                }
                st.primed = self.prebuffer == 0;
                return (PyBytes::new(py, &out), underrun);
            }

            let to_read = req.min(st.size);
            st.pop_into(to_read, self.capacity, &mut out[..to_read]);
            if to_read < req {
                underrun = !st.eos;
                if underrun {
                    st.underrun_count += 1;
                }
                st.primed = self.prebuffer == 0;
            } else {
                underrun = false;
            }
        }

        (PyBytes::new(py, &out), underrun)
    }

    fn flush_with_fade(&self) -> usize {
        let mut st = self.lock_state();
        let discarded = st.size;
        if discarded == 0 {
            st.read_pos = 0;
            st.write_pos = 0;
            st.primed = self.prebuffer == 0;
            st.eos = false;
            return 0;
        }

        if self.fade_out_bytes > 0 && self.sample_width == 2 {
            let tail_len = (st.size.min(self.fade_out_bytes) / self.sample_width)
                * self.sample_width;
            if tail_len > 0 {
                let mut tail = vec![0u8; tail_len];
                st.pop_into(tail_len, self.capacity, &mut tail);
                fade_out_in_place_pcm16(&mut tail);
                st.buf[..tail_len].copy_from_slice(&tail);
                st.read_pos = 0;
                st.write_pos = tail_len % self.capacity;
                st.size = tail_len;
                st.primed = true;
                st.eos = true;
                return discarded.saturating_sub(tail_len);
            }
        }

        st.read_pos = 0;
        st.write_pos = 0;
        st.size = 0;
        st.primed = self.prebuffer == 0;
        st.eos = false;
        discarded
    }

    fn clear(&self) -> usize {
        let mut st = self.lock_state();
        let discarded = st.size;
        st.read_pos = 0;
        st.write_pos = 0;
        st.size = 0;
        st.primed = self.prebuffer == 0;
        st.eos = false;
        discarded
    }
}
