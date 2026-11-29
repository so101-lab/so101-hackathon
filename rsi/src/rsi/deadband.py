"""Cancel each servo's direction-dependent resting error, learned from the arm's own joint feedback.

The SO-101's servos hold position with proportional gain only. A joint therefore stops short of its
command, by an amount that depends on which way it last travelled (gear friction) around a constant
sag (gravity). Measured on the bench arm (2026-11-29, 178 moves in the air), command minus measured:

    shoulder_pan   +9.9 / -9.9 mrad      shoulder_lift  -4.7 / -28.4 mrad
    elbow_flex     -5.0 / -34.4 mrad     wrist_flex     +2.5 / -14.1 mrad

At the pen tip that is 4 to 9 mm of lag behind every target and 2 to 4 mm of height change between
strokes drawn towards and away from the base: short lines that only blot, and one drawing that is
pressed hard in one direction and too light to ink in the other.

Only the direction-dependent half is cancelled. The sag stays, so the taught page plane and the
camera crop, which were both set with the sag present, still hold.
"""

from dataclasses import dataclass, field

FORWARD, BACKWARD = 1, -1


@dataclass
class JointDeadband:
    """Per joint: where it rests relative to its command after travelling each way."""

    smoothing: float = 0.25  # weight of the newest observation: the resting error varies by a few mrad
    min_travel_rad: float = 0.003  # a joint asked to move less than this has not left its earlier resting state
    max_lead_rad: float = 0.07  # more than any joint has shown; a wild estimate must not swing the arm
    _rest: list[dict[int, float]] = field(init=False, default_factory=list)
    _direction: list[int] = field(init=False, default_factory=list)
    _travelled: list[bool] = field(init=False, default_factory=list)
    _last_target: list[float] = field(init=False, default_factory=list)

    def start_from(self, joints: list[float]) -> None:
        """Where the arm is now: before the first command, or after a move that ended somewhere unplanned."""
        if len(self._rest) != len(joints):
            self._rest = [{} for _ in joints]
            self._direction = [0] * len(joints)
        self._last_target = list(joints)
        self._travelled = [False] * len(joints)

    def command(self, target: list[float]) -> list[float]:
        """The joints to command so the arm comes to rest at `target` (give or take the sag)."""
        if len(self._last_target) != len(target):
            raise ValueError("Call start_from with the arm's measured joints before the first command")
        for joint, travel in enumerate(now - before for now, before in zip(target, self._last_target)):
            self._travelled[joint] = abs(travel) >= self.min_travel_rad
            if self._travelled[joint]:
                self._direction[joint] = FORWARD if travel > 0 else BACKWARD
        self._last_target = list(target)
        return [angle + self._lead(joint) for joint, angle in enumerate(target)]

    def observe(self, commanded: list[float], measured: list[float]) -> None:
        """Learn from a finished move: each joint that travelled now rests at `commanded - measured`."""
        for joint, (sent, got) in enumerate(zip(commanded, measured)):
            if not self._travelled[joint]:
                continue
            rest, direction = self._rest[joint], self._direction[joint]
            earlier = rest.get(direction)
            error = sent - got
            rest[direction] = error if earlier is None else earlier + self.smoothing * (error - earlier)

    def learned(self) -> bool:
        """True once every joint has been seen resting after travel in both directions."""
        return bool(self._rest) and all(len(rest) == 2 for rest in self._rest)

    def table_mrad(self) -> list[dict[str, float]]:
        """The resting errors as logged with each round."""
        names = {FORWARD: "forward", BACKWARD: "backward"}
        return [{names[d]: round(error * 1000, 1) for d, error in sorted(rest.items())} for rest in self._rest]

    def _lead(self, joint: int) -> float:
        rest, direction = self._rest[joint], self._direction[joint]
        if direction == 0 or len(rest) < 2:
            return 0.0  # until both directions are known the sag cannot be told from the friction
        lead = rest[direction] - (rest[FORWARD] + rest[BACKWARD]) / 2
        return max(-self.max_lead_rad, min(self.max_lead_rad, lead))
