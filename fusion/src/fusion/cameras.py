"""Depth cameras as sources of optical-frame point clouds.

Each opens its camera through the vendor SDK, so the station must not hold the same camera:
the D405's colour and depth come from one sensor, and depth fails to start while the station streams colour.
"""

import numpy as np

from fusion.geometry import Intrinsics, deproject

TIMEOUT_MS = 200


class RealSenseDepth:
    """Intel RealSense (the D405 on the wrist)."""

    def __init__(self, near: float, far: float, stride: int, width: int = 848, height: int = 480) -> None:
        import pyrealsense2 as rs

        self.near, self.far, self.stride = near, far, stride
        self._pipeline = rs.pipeline()
        config = rs.config()
        config.enable_stream(rs.stream.depth, width, height, rs.format.z16, 30)
        profile = self._pipeline.start(config)
        # The D405 reports 0.1 mm per unit, not the 1 mm of most RealSense models.
        self._scale = profile.get_device().first_depth_sensor().get_depth_scale()
        stream = profile.get_stream(rs.stream.depth).as_video_stream_profile().get_intrinsics()
        self._intrinsics = Intrinsics(stream.fx, stream.fy, stream.ppx, stream.ppy)

    def points(self) -> np.ndarray | None:
        ok, frames = self._pipeline.try_wait_for_frames(TIMEOUT_MS)
        if not ok:
            return None
        depth = np.asanyarray(frames.get_depth_frame().get_data()) * self._scale
        return deproject(depth, self._intrinsics, self.near, self.far, self.stride)

    def close(self) -> None:
        self._pipeline.stop()


class OrbbecDepth:
    """Orbbec (the Dabai DC1 on top). Needs the SDK's udev rules for USB access."""

    def __init__(self, near: float, far: float, stride: int) -> None:
        import pyorbbecsdk as ob

        self.near, self.far, self.stride = near, far, stride
        self._pipeline = ob.Pipeline()
        profile = self._pipeline.get_stream_profile_list(ob.OBSensorType.DEPTH_SENSOR).get_default_video_stream_profile()
        config = ob.Config()
        config.enable_stream(profile)
        self._pipeline.start(config)
        intrinsic = profile.get_intrinsic()
        self._intrinsics = Intrinsics(intrinsic.fx, intrinsic.fy, intrinsic.cx, intrinsic.cy)

    def points(self) -> np.ndarray | None:
        frames = self._pipeline.wait_for_frames(TIMEOUT_MS)
        depth_frame = frames.get_depth_frame() if frames else None
        if depth_frame is None:
            return None
        shape = (depth_frame.get_height(), depth_frame.get_width())
        raw = np.frombuffer(depth_frame.get_data(), dtype=np.uint16).reshape(shape)
        depth = raw * (depth_frame.get_depth_scale() / 1000.0)  # the SDK's scale is millimetres per unit
        return deproject(depth, self._intrinsics, self.near, self.far, self.stride)

    def close(self) -> None:
        self._pipeline.stop()
