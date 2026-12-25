import os
import numpy as np
import pytest

from synapse.audio.wakeword import TFLiteMFEDetector, build_ei_mfe_filterbank

MODEL_PATH = os.path.join("assets", "models", "centrumkws.lite")


def test_filterbank_shape_and_bounds():
    fb = build_ei_mfe_filterbank(num_filters=40, fft_length=256, sampling_freq=16000)
    assert fb.shape == (40, 129)
    assert np.all(fb >= 0.0)
    assert np.all(fb <= 1.0)


@pytest.mark.skipif(not os.path.exists(MODEL_PATH), reason="centrumkws.lite test model not present")
def test_tflite_mfe_detector_inference_and_reset():
    with TFLiteMFEDetector(model_path=MODEL_PATH, threshold=0.75, target_class_index=0) as detector:
        # 1. Silence should be gated by RMS and never trigger
        silence = np.zeros(1280, dtype=np.float32)
        res_silence = detector.process(silence)
        assert res_silence.detected is False
        assert res_silence.score == 0.0
        assert res_silence.engine == "tflite_mfe"

        # 2. Loud synthetic noise should pass RMS gate and produce a valid probability score
        rng = np.random.default_rng(42)
        noise = rng.uniform(-0.5, 0.5, size=16000).astype(np.float32)
        res_noise = detector.process(noise)
        assert 0.0 <= res_noise.score <= 1.0

        # 3. Reset clears buffer
        detector.reset()
        assert float(np.max(np.abs(detector._audio_buffer))) == 0.0
