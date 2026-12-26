"""Every delay of the Wi-Fi listener, in one place, in seconds."""

from __future__ import annotations

# How often what nobody asked for is looked at: a client away, a message the broker did not acknowledge.
TICK = 5.0
HEALTH_EVERY = 10.0
# The listener's state and what it measures of itself are published this often.
MEASURE_EVERY = 60.0
# The service reports itself unhealthy after this long without a broker.
MQTT_GRACE = 300.0
# A capture that stopped is opened again after this long, doubling up to the longest wait.
RECOVER_FIRST, RECOVER_LONGEST = 10.0, 300.0
# The summary line of the log: a first one soon after the start, when it helps most, then at
# a steady interval.
SUMMARY_FIRST, SUMMARY_EVERY = 60.0, 900.0
# A radio that announced a change of channel is also listened for where it said it goes, for
# this long after its last announcement: a switch that was called off is then forgotten.
SWITCH_WATCH = 120.0
# The longest time a sweep stays on each frequency: two beacons of a radio, whatever the time
# given to the channels of the declared radios.
SWEEP_DWELL = 0.25
# With nothing to listen for, the plan is looked at again this often.
IDLE_PLAN = 60.0
# A frequency the card refuses is left out for this long.
REFUSED_FOR = 3600.0
# An analysis stays this long on each channel, less when the card has so many of them that the
# whole would last longer than this, and never under the last one: a radio beacons ten times in it.
ANALYSIS_DWELL, ANALYSIS_LONGEST, ANALYSIS_SHORTEST = 3.0, 150.0, 1.0
# The time the reader is given to take the last frames of an analysis.
ANALYSIS_REST = 0.3
