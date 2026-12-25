"""Passive Wi-Fi listener for Network Center.

The listener puts an unused Wi-Fi card in monitor mode, lets the kernel keep only the
frames that carry a BSSID declared in Network Center, and publishes what it hears to Home
Assistant through MQTT discovery: one device tracker per client heard on a declared
access point, one sensor per declared radio heard, and the text entities through which
Network Center tells it which BSSIDs to keep. It transmits nothing.
"""

# The listener is versioned with the integration it serves; the image build checks that
# this value matches the integration manifest.
__version__ = "2026.12.3.16"

# The contract version published in every attributes payload (docs/listener-contract.md).
CONTRACT_VERSION = 1
