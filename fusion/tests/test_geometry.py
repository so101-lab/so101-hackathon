import numpy as np

from fusion import geometry as geo


def test_look_at_points_optical_z_at_target_with_y_down():
    camera = geo.look_at_pose((0.4, 0.3, 0.4), (0.1, 0.0, 0.0))
    forward = camera[:3, 2]
    expected = np.subtract((0.1, 0.0, 0.0), (0.4, 0.3, 0.4))
    assert np.allclose(forward, expected / np.linalg.norm(expected))
    assert camera[2, 1] < 0  # image +Y has a downward component
    assert np.allclose(camera[:3, :3] @ camera[:3, :3].T, np.eye(3))


def test_target_lands_on_optical_axis():
    camera = geo.look_at_pose((0.4, 0.3, 0.4), (0.1, 0.0, 0.0))
    in_camera = geo.transform(np.array([[0.1, 0.0, 0.0]]), np.linalg.inv(camera))
    assert np.allclose(in_camera[0, :2], 0.0, atol=1e-9) and in_camera[0, 2] > 0


def test_deproject_centre_pixel_and_range():
    depth = np.zeros((4, 6))
    depth[2, 3] = 0.5  # the principal point
    depth[0, 0] = 2.0  # beyond far
    points = geo.deproject(depth, geo.Intrinsics(100.0, 100.0, 3.0, 2.0), near=0.1, far=1.0, stride=1)
    assert np.allclose(points, [[0.0, 0.0, 0.5]])


def test_deproject_stride_keeps_pixel_coordinates():
    depth = np.full((4, 4), 1.0)
    points = geo.deproject(depth, geo.Intrinsics(1.0, 1.0, 0.0, 0.0), near=0.1, far=2.0, stride=2)
    assert sorted(map(tuple, points[:, :2])) == [(0, 0), (0, 2), (2, 0), (2, 2)]


def test_fuse_labels_overlap_as_both():
    top = np.array([[0, 0, 0], [1, 0, 0]])
    wrist = np.array([[1, 0, 0], [2, 0, 0]])
    keys, labels = geo.fuse(top, wrist)
    assert dict(zip(map(tuple, keys), labels)) == {(0, 0, 0): geo.TOP, (1, 0, 0): geo.BOTH, (2, 0, 0): geo.WRIST}


def test_voxel_keys_drop_sparse_voxels():
    points = np.array([[0.001, 0.001, 0.001]] * 3 + [[0.05, 0.05, 0.05]])
    assert geo.voxel_keys(points, 0.01, 3).tolist() == [[0, 0, 0]]
