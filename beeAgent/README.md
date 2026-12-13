# beeAgent

A standalone local animation lab with 50 pixel bees. A shared canvas reuses the two animated GIFs and keeps the swarm lightweight.

Run from the repository root with:
python -m http.server 1357 --bind 127.0.0.1 --directory beeAgent

Open http://127.0.0.1:1357/. The launch sequence starts automatically, and bee size and positions adapt to the work-cell grid.
