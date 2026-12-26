"""The Wi-Fi listener: an unused card in monitor mode, what it hears, and what it says of it.

``listener`` runs the whole. It shares one ``State`` between its parts, each of which does one
thing: ``tuner`` chooses the channels, ``analysis`` measures them all when asked, ``orders``
applies what Network Center asks, ``publisher`` says what changed, ``retained`` takes back what
the broker kept, and ``narrator`` writes the log.

The other modules know nothing of a session nor of a card in use: ``frames`` and ``airtime``
read what was heard, ``tracker`` decides who is present, ``hopper`` plans the passes,
``channels`` and ``addresses`` hold the rules of the bands and of the lists, ``contract``
writes the topics and the payloads, ``radio`` and ``capture`` drive the card and its socket.
"""
