"""How the agent speaks with Network Center: through the MQTT broker of Home Assistant, or straight to it.

``link.py`` says what a link is, ``mqtt.py`` calls the broker, ``direct.py`` answers Network
Center when it calls, and ``messages.py`` holds what the agent says, whatever the link. A link
carries messages and knows nothing of what they say.
"""

# What the status topic of an agent, and of a Wi-Fi listener, says.
ONLINE, OFFLINE = "online", "offline"
