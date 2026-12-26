"""How the agent speaks with Network Center: through the MQTT broker of Home Assistant.

A link carries messages and knows nothing of what they say.
"""

# What the status topic of an agent, and of a Wi-Fi listener, says.
ONLINE, OFFLINE = "online", "offline"
