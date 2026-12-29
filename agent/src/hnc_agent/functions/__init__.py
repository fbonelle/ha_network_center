"""What the agent does on the networks it is attached to: one file for each function, all of one shape.

``core/function.py`` gives that shape, and keeps each one at work. A function here:

- only asks the private networks the host is directly attached to, as ``core/host.py`` reads them;
- holds what it finds in a ``Finds``, which bounds it, dates it and forgets it; one that finds devices is
  a ``Finder``, which tells and erases them for it;
- never says anything to a link: ``agent.py`` publishes what ``found()`` gives.

Adding one: write its file, name it in ``service.py``, describe what it finds in
``docs/agent-contract.md`` and its schema, and give it its tests in ``tests/functions/``.
"""
