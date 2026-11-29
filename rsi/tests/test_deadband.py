import pytest

from rsi.deadband import JointDeadband

REST = {1: 0.010, -1: -0.030}  # command minus measured after travelling each way: sag -0.010, friction 0.020


def servo(command: float, direction: int) -> float:
    """Where a proportional-only servo comes to rest."""
    return command - REST[direction]


def drive(deadband: JointDeadband, targets: list[float], start: float = 0.0) -> list[float]:
    """Send each target through the compensator and the servo; return where the joint rested."""
    deadband.start_from([start])
    rested, at = [], start
    for target in targets:
        (command,) = deadband.command([target])
        at = servo(command, 1 if target > at else -1)
        deadband.observe([command], [at])
        rested.append(at)
    return rested


def test_uncompensated_until_both_directions_are_known():
    deadband = JointDeadband()
    deadband.start_from([0.0])
    assert deadband.command([0.1]) == [0.1]
    deadband.observe([0.1], [servo(0.1, 1)])
    assert not deadband.learned()
    assert deadband.command([0.2]) == [0.2]


def test_rests_at_the_same_offset_whichever_way_it_came():
    rested = drive(JointDeadband(), [0.10, 0.00, 0.10, 0.05, 0.12, 0.02])
    offsets = [at - target for at, target in zip(rested[2:], [0.10, 0.05, 0.12, 0.02])]
    # Only the sag is left: without the lead the offsets would alternate between -0.010 and +0.030.
    assert offsets == pytest.approx([0.010] * 4, abs=1e-9)


def test_a_joint_that_barely_moves_keeps_its_resting_state():
    deadband = JointDeadband()
    drive(deadband, [0.10, 0.00, 0.10])
    (before,) = deadband.command([0.10])
    (after,) = deadband.command([0.1005])
    assert after - before == pytest.approx(0.0005)


def test_lead_is_capped_and_the_table_reports_millirad():
    deadband = JointDeadband(max_lead_rad=0.01)
    drive(deadband, [0.10, 0.00, 0.10])
    (command,) = deadband.command([0.20])
    assert command - 0.20 == pytest.approx(0.01)
    assert deadband.table_mrad() == [{"backward": -30.0, "forward": 10.0}]


def test_command_needs_a_starting_pose():
    with pytest.raises(ValueError):
        JointDeadband().command([0.0])
