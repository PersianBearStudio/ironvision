"""Hand tracking built on MediaPipe.

Three layers:

``HandDetector``
    A thin, version-tolerant wrapper around MediaPipe's Tasks API. It works
    with both the modern ``mediapipe.tasks.python.vision`` interface and the
    legacy ``mediapipe.solutions`` one, so the app keeps running across
    MediaPipe releases.

``HandTracker``
    The full pipeline: enhance the frame, detect, recover from dropouts, retry
    on a mirrored frame and smooth the landmarks.

``Hand``
    A single detected hand: 21 landmarks in normalised coordinates.
"""

from __future__ import annotations

import contextlib
import os
import time
import urllib.request
import zipfile

import cv2
import numpy as np

from . import paths
from .console import enable_utf8, muted_output, quiet_logs
from .vision import FrameEnhancer, HandTrackMemory, frame_light

enable_utf8()
quiet_logs()

# ---------------------------------------------------------------------------
#  Hand landmark indices (MediaPipe's 21-point layout)
# ---------------------------------------------------------------------------
WRIST = 0
THUMB_TIP, THUMB_IP = 4, 3
INDEX_MCP, INDEX_PIP, INDEX_TIP = 5, 6, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_TIP = 9, 10, 12
RING_MCP, RING_PIP, RING_TIP = 13, 14, 16
PINKY_MCP, PINKY_PIP, PINKY_TIP = 17, 18, 20

FINGER_TIPS = (THUMB_TIP, INDEX_TIP, MIDDLE_TIP, RING_TIP, PINKY_TIP)
FINGER_PIPS = (THUMB_IP, INDEX_PIP, MIDDLE_PIP, RING_PIP, PINKY_PIP)
FINGER_MCPS = (2, INDEX_MCP, MIDDLE_MCP, RING_MCP, PINKY_MCP)
FINGER_NAMES = ("THUMB", "INDEX", "MIDDLE", "RING", "PINKY")

HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)

_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
_MODEL_NAME = "hand_landmarker.task"
_MODEL_MIN_BYTES = 5_000_000        # the real archive is about 7.8 MB


def _model_ok(path: str) -> bool:
    """True when the cached model is complete and actually readable.

    ``.task`` files are ZIP archives (with a two-byte prefix), so the reliable
    test is whether the archive structure is intact: a truncated download loses
    its central directory and fails here.
    """
    try:
        if os.path.getsize(path) < _MODEL_MIN_BYTES:
            return False
    except OSError:
        return False
    try:
        with zipfile.ZipFile(path) as archive:
            return bool(archive.namelist())
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


class Hand:
    """One detected hand."""

    __slots__ = ("label", "score", "landmarks", "stale")

    def __init__(self, label: str, score: float, landmarks: np.ndarray, stale: bool = False):
        self.label = label                                    # "Left" or "Right"
        self.score = float(score) if np.isfinite(score) else 0.0
        # (21, 3) normalised coordinates; corrupt values are sanitised here so
        # nothing downstream can ever receive NaN.
        self.landmarks = np.nan_to_num(
            np.asarray(landmarks, dtype=np.float32), nan=0.5, posinf=1.25, neginf=-0.25
        )
        self.stale = stale                                    # position held through a dropout

    def pixel(self, width: int, height: int) -> np.ndarray:
        """Return the landmarks converted to image pixels."""
        pts = self.landmarks[:, :2].copy()
        pts[:, 0] *= width
        pts[:, 1] *= height
        return pts

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Hand {self.label} score={self.score:.2f}>"


class HandDetector:
    """Version-tolerant MediaPipe hand detector."""

    def __init__(
        self,
        max_hands: int = 2,
        detection_confidence: float = 0.6,
        tracking_confidence: float = 0.6,
        cpu_threads: int = 2,
        verbose: bool = True,
    ):
        self.max_hands = max_hands
        self.verbose = verbose
        self.backend = "none"
        self._detection_confidence = detection_confidence
        self._tracking_confidence = tracking_confidence
        self._cpu_threads = cpu_threads
        self._legacy = None
        self._tasks = None
        self._mp = None
        self._last_ts = -1
        self._first_detect = True

        errors = []
        for setup in (self._setup_legacy, self._setup_tasks):
            try:
                with muted_output():
                    name = setup()
                if name:
                    self.backend = name
                    break
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{setup.__name__}: {exc}")

        if self.backend == "none":
            raise RuntimeError(
                "No usable MediaPipe hand-tracking backend was found:\n  " + "\n  ".join(errors)
            )
        if verbose:
            print(f"[ironvision] backend = {self.backend}")

    # ---------------------------------------------------------------- legacy
    def _setup_legacy(self) -> str | None:
        import mediapipe as mp

        if not hasattr(mp, "solutions"):
            raise AttributeError("mediapipe.solutions is unavailable")
        self._mp = mp
        self._legacy = mp.solutions.hands.Hands(
            static_image_mode=False,
            max_num_hands=self.max_hands,
            model_complexity=0,
            min_detection_confidence=self._detection_confidence,
            min_tracking_confidence=self._tracking_confidence,
        )
        return "legacy-solutions"

    # ----------------------------------------------------------------- tasks
    def _setup_tasks(self) -> str | None:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        # Two attempts: a corrupt cached model makes the runtime fail with
        # "Unable to open zip archive", so on the second try we drop the cache
        # and download it again. Without this, an interrupted download would
        # break the app permanently.
        last_error: Exception | None = None
        for attempt in (0, 1):
            model_path = self._ensure_model(force=attempt == 1)
            try:
                base = BaseOptions(model_asset_path=model_path)
                # Leaving this unset makes MediaPipe spawn a very large thread
                # pool on some machines: roughly 4x slower inference and wasted CPU.
                if self._cpu_threads:
                    base.cpu_num_threads = int(self._cpu_threads)
                self._tasks = vision.HandLandmarker.create_from_options(
                    vision.HandLandmarkerOptions(
                        base_options=base,
                        running_mode=vision.RunningMode.VIDEO,
                        num_hands=self.max_hands,
                        min_hand_detection_confidence=self._detection_confidence,
                        min_hand_presence_confidence=self._detection_confidence,
                        min_tracking_confidence=self._tracking_confidence,
                    )
                )
                return "tasks-HandLandmarker"
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if attempt == 0 and self.verbose:
                    print("[ironvision] the cached model could not be loaded, downloading it again...")
        raise last_error  # type: ignore[misc]

    @staticmethod
    def _ensure_model(force: bool = False) -> str:
        """Return the model path, downloading it once when necessary.

        The download is streamed into a temporary file, verified against the
        advertised size and only then renamed into place, so an interrupted or
        truncated transfer can never masquerade as a usable model.
        """
        path = paths.model_file(_MODEL_NAME)
        if not force and _model_ok(path):
            return path
        with contextlib.suppress(OSError):
            os.remove(path)
        tmp = path + ".part"
        print("[ironvision] downloading the hand-tracking model (one time only)...")
        try:
            request = urllib.request.Request(_MODEL_URL, headers={"User-Agent": "ironvision"})
            with urllib.request.urlopen(request, timeout=60) as response:
                expected = int(response.headers.get("Content-Length") or 0)
                written = 0
                with open(tmp, "wb") as handle:
                    while True:
                        chunk = response.read(262_144)
                        if not chunk:
                            break
                        handle.write(chunk)
                        written += len(chunk)
            if expected and written != expected:
                raise RuntimeError(f"the model download was truncated ({written}/{expected} bytes)")
            if written < _MODEL_MIN_BYTES:
                raise RuntimeError(f"the model download looks incomplete ({written} bytes)")
            os.replace(tmp, path)
        finally:
            with contextlib.suppress(OSError):
                if os.path.exists(tmp):
                    os.remove(tmp)
        return path

    # -------------------------------------------------------------------- api
    def detect(self, rgb_frame: np.ndarray) -> list[Hand]:
        """Run detection on an RGB frame and return the hands found."""
        first, self._first_detect = self._first_detect, False
        if first:
            # The very first inference prints a few lines of native logging.
            with muted_output():
                return self._detect_backend(rgb_frame)
        return self._detect_backend(rgb_frame)

    def _detect_backend(self, rgb_frame: np.ndarray) -> list[Hand]:
        if self.backend == "legacy-solutions":
            return self._detect_legacy(rgb_frame)
        if self.backend == "tasks-HandLandmarker":
            return self._detect_tasks(rgb_frame)
        return []

    def _detect_legacy(self, rgb: np.ndarray) -> list[Hand]:
        rgb.flags.writeable = False
        result = self._legacy.process(rgb)
        rgb.flags.writeable = True
        hands: list[Hand] = []
        for index, hand_landmarks in enumerate(result.multi_hand_landmarks or []):
            label, score = "", 0.0
            if result.multi_handedness and index < len(result.multi_handedness):
                classification = result.multi_handedness[index].classification[0]
                label, score = classification.label, classification.score
            hands.append(Hand(label, score, [(lm.x, lm.y, lm.z) for lm in hand_landmarks.landmark]))
        return hands

    def _detect_tasks(self, rgb: np.ndarray) -> list[Hand]:
        mp = self._mp
        timestamp = int(time.perf_counter() * 1000)
        if timestamp <= self._last_ts:
            timestamp = self._last_ts + 1
        self._last_ts = timestamp
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        result = self._tasks.detect_for_video(image, timestamp)
        hands: list[Hand] = []
        for index, landmarks in enumerate(result.hand_landmarks or []):
            label, score = "", 0.0
            if result.handedness and index < len(result.handedness):
                category = result.handedness[index][0]
                label, score = category.category_name, category.score
            hands.append(Hand(label, score, [(lm.x, lm.y, lm.z) for lm in landmarks]))
        return hands

    def close(self) -> None:
        with muted_output():
            for obj in (self._legacy, self._tasks):
                try:
                    if obj is not None:
                        obj.close()
                except Exception:  # noqa: BLE001
                    pass


# ===========================================================================
#  Tracking pipeline
# ===========================================================================
class HandTracker:
    """Everything that has to happen before gesture recognition.

    1. Enhance the frame for low-light conditions.
    2. Detect hands; when nothing is found, periodically retry on a mirror.
    3. Smooth the landmarks with a One-Euro filter and reject impossible jumps.
    4. Hold the last known position through short dropouts so the pointer
       does not jump.
    """

    def __init__(
        self,
        max_hands: int = 2,
        detection_confidence: float = 0.45,
        tracking_confidence: float = 0.45,
        enhance: bool = True,
        flip_fallback: bool = True,
        lost_hold: float = 0.30,
        filter_min_cutoff: float = 0.8,
        filter_beta: float = 4.0,
        filter_max_speed: float = 4.5,
        cpu_threads: int = 2,
    ):
        self.detector = HandDetector(
            max_hands=max_hands,
            detection_confidence=detection_confidence,
            tracking_confidence=tracking_confidence,
            cpu_threads=cpu_threads,
            verbose=True,
        )
        self.enhancer = FrameEnhancer()
        self.enhance = enhance
        self.flip_fallback = flip_fallback
        self.lost_hold = lost_hold
        self.memory = HandTrackMemory(
            min_cutoff=filter_min_cutoff, beta=filter_beta, max_speed=filter_max_speed
        )
        self.last_hands: list[Hand] = []
        self.last_seen = 0.0
        self.light = 0.5
        self.quality = 0.0
        self.used_flip = False
        self.display_frame: np.ndarray | None = None
        self._last_update = 0.0
        self._last_flip = 0.0

    @property
    def lost_for(self) -> float:
        """Seconds since a hand was last seen (large before the first detection)."""
        return max(0.0, time.perf_counter() - self.last_seen) if self.last_seen else 999.0

    def update(self, frame_bgr: np.ndarray, now: float | None = None) -> list[Hand]:
        now = time.perf_counter() if now is None else now
        dt = 1.0 / 30.0 if self._last_update <= 0 else max(now - self._last_update, 1e-3)
        self._last_update = now

        if self.enhance:
            detect_frame, light = self.enhancer.apply(frame_bgr)
        else:
            detect_frame, light = frame_bgr, frame_light(frame_bgr)
        self.light = light
        self.display_frame = detect_frame

        hands = self.detector.detect(cv2.cvtColor(detect_frame, cv2.COLOR_BGR2RGB))
        self.used_flip = False

        # Nothing found for a while: retry on the mirrored frame (throttled so
        # an empty scene never costs two inferences per frame).
        if (
            not hands
            and self.flip_fallback
            and (now - self.last_seen) > 0.5
            and (now - self._last_flip) > 0.4
        ):
            self._last_flip = now
            flipped = cv2.flip(detect_frame, 1)
            alternative = self.detector.detect(cv2.cvtColor(flipped, cv2.COLOR_BGR2RGB))
            if alternative:
                for hand in alternative:
                    hand.landmarks[:, 0] = 1.0 - hand.landmarks[:, 0]
                    if hand.label == "Right":
                        hand.label = "Left"
                    elif hand.label == "Left":
                        hand.label = "Right"
                hands = alternative
                self.used_flip = True

        if hands:
            self.last_seen = now
            smoothed: list[Hand] = []
            for hand in hands:
                palm = hand.landmarks[[0, 5, 9, 13, 17], :2].mean(axis=0)
                smoother = self.memory.match(palm)
                points = smoother.apply(hand.landmarks, dt)
                hand.landmarks = np.concatenate(
                    [points, hand.landmarks[:, 2:3]], axis=1
                ).astype(np.float32)
                self.memory.commit(palm, smoother)
                smoothed.append(hand)
            self.last_hands = smoothed
            self.quality = self._quality(smoothed)
            return smoothed

        # Hand lost: hold the last position briefly so the pointer stays put.
        if (now - self.last_seen) <= self.lost_hold and self.last_hands:
            self.quality *= 0.7
            return [Hand(h.label, h.score, h.landmarks.copy(), stale=True) for h in self.last_hands]

        if self.last_hands:
            self.memory.reset()
        self.last_hands = []
        self.quality *= 0.5
        return []

    @staticmethod
    def _quality(hands: list[Hand]) -> float:
        """Tracking quality from apparent hand size and the model's own score."""
        sizes = [float(np.linalg.norm(h.landmarks[9, :2] - h.landmarks[0, :2])) for h in hands]
        score = sum(h.score for h in hands) / max(len(hands), 1)
        size_factor = min(1.0, max(sizes) / 0.16)
        return float(min(1.0, 0.55 * size_factor + 0.45 * score))

    def close(self) -> None:
        self.detector.close()
