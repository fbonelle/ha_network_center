"""The agent of Network Center: what a small service placed on a network sees for it.

The agent runs the functions Network Center turns on: who is there, who arrives, the names
devices announce or answer, whether an equipment is there, and what the Wi-Fi carries. It says
what it finds through the MQTT broker of Home Assistant, or straight to Network Center, and
answers a few orders. It never changes any equipment.
"""

# The agent is versioned with the integration it serves; the image build checks that this
# value matches the integration manifest.
__version__ = "2026.12.3.18"

# The version of the messages between an agent and Network Center (docs/agent-contract.md).
AGENT_CONTRACT_VERSION = 1

# The version of the contract of a Wi-Fi listener, in every attributes payload (docs/listener-contract.md).
CONTRACT_VERSION = 1
