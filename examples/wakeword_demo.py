"""
Live microphone test for Synapse TFLiteMFEDetector (Edge Impulse MFE v4).

Usage:
    uv run python examples/wakeword_demo.py
    uv run python examples/wakeword_demo.py --model assets/models/centrumkws.lite --threshold 0.75 --target-class 0
"""

import argparse
import os
import sys

from synapse.audio.stream import AudioStreamer
from synapse.audio.wakeword import TFLiteMFEDetector


def main() -> None:
    parser = argparse.ArgumentParser(description="Live Synapse Wakeword Demo (TFLite MFE v4)")
    parser.add_argument(
        "--model",
        default="assets/models/centrumkws.lite",
        help="Path to the .lite / .tflite KWS model",
    )
    parser.add_argument("--threshold", type=float, default=0.75, help="Detection threshold (0.0-1.0)")
    parser.add_argument("--target-class", type=int, default=0, help="Target class index in model output")
    parser.add_argument("--min-rms", type=float, default=80.0, help="Minimum buffer RMS gate")
    args = parser.parse_args()

    if not os.path.exists(args.model):
        print(f"Model not found: {args.model}", file=sys.stderr)
        sys.exit(1)

    detector = TFLiteMFEDetector(
        model_path=args.model,
        threshold=args.threshold,
        target_class_index=args.target_class,
        min_rms=args.min_rms,
    )
    streamer = AudioStreamer()

    print(f"Listening with {args.model} (threshold={args.threshold}, class={args.target_class})... Ctrl+C to stop.")
    streamer.start()
    try:
        while True:
            chunk = streamer.get_chunk()
            res = detector.process(chunk)
            if res.detected:
                print(f"\n[WAKEWORD DETECTED] keyword={res.keyword} score={res.score:.4f}")
                detector.reset()
            elif res.score > 0.15:
                print(f"  score={res.score:.4f}", end="\r", flush=True)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        streamer.stop()
        detector.close()


if __name__ == "__main__":
    main()
