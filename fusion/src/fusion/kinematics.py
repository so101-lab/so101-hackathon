"""Forward kinematics on a URDF parsed by Rerun, so the viewer and the fusion share one model."""

import numpy as np
import rerun.urdf as rru

from fusion.geometry import axis_angle_matrix, pose, rpy_matrix

MOVING = {"revolute", "continuous"}


class Chain:
    def __init__(self, tree: rru.UrdfTree) -> None:
        self.tree = tree
        self._parent_joint = {joint.child_link: joint for joint in tree.joints()}

    def link_pose(self, link: str, joint_values: dict[str, float]) -> np.ndarray:
        """The link's pose in the root link's frame."""
        matrix = np.eye(4)
        while link in self._parent_joint:
            joint = self._parent_joint[link]
            matrix = self._joint_matrix(joint, joint_values) @ matrix
            link = joint.parent_link
        return matrix

    @staticmethod
    def _joint_matrix(joint: rru.UrdfJoint, joint_values: dict[str, float]) -> np.ndarray:
        origin = pose(rpy_matrix(*joint.origin_rpy), joint.origin_xyz)
        if joint.joint_type not in MOVING:
            return origin
        angle = joint_values.get(joint.name, 0.0)
        return origin @ pose(axis_angle_matrix(joint.axis, angle), (0.0, 0.0, 0.0))
