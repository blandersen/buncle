```
__/\\\\\\\\\\\\\____/\\\________/\\\__/\\\\\_____/\\\________/\\\\\\\\\__/\\\______________/\\\\\\\\\\\\\\\_
 _\/\\\/////////\\\_\/\\\_______\/\\\_\/\\\\\\___\/\\\_____/\\\////////__\/\\\_____________\/\\\///////////__
  _\/\\\_______\/\\\_\/\\\_______\/\\\_\/\\\/\\\__\/\\\___/\\\/___________\/\\\_____________\/\\\_____________
   _\/\\\\\\\\\\\\\\__\/\\\_______\/\\\_\/\\\//\\\_\/\\\__/\\\_____________\/\\\_____________\/\\\\\\\\\\\_____
    _\/\\\/////////\\\_\/\\\_______\/\\\_\/\\\\//\\\\/\\\_\/\\\_____________\/\\\_____________\/\\\///////______
     _\/\\\_______\/\\\_\/\\\_______\/\\\_\/\\\_\//\\\/\\\_\//\\\____________\/\\\_____________\/\\\_____________
      _\/\\\_______\/\\\_\//\\\______/\\\__\/\\\__\//\\\\\\__\///\\\__________\/\\\_____________\/\\\_____________
       _\/\\\\\\\\\\\\\/___\///\\\\\\\\\/___\/\\\___\//\\\\\____\////\\\\\\\\\_\/\\\\\\\\\\\\\\\_\/\\\\\\\\\\\\\\\_
        _\/////////////_______\/////////_____\///_____\/////________\/////////__\///////////////__\///////////////__
```

# Buncle

A collection of classic-style arcade games written in Python with pygame, plus a launcher
menu to pick and play them.

## Setup

Requires Python 3.11 or newer (the launcher uses `tomllib`). All Python dependencies are
listed in `requirements.txt`.

**conda**

```bash
conda env create -f environment.yml      # creates the "buncle" env
conda activate buncle
```

To use a different env name, add `-n <name>` to the create command. If you already have
an environment you want to use, activate it and run `pip install -r requirements.txt`.

**venv / pip**

```bash
python -m venv .venv
source .venv/bin/activate                # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Play

```bash
python launcher.py
```

Use UP/DOWN (or the mouse) to pick a game and ENTER to play it. Press ESC in a game to
return to the menu, and ESC in the menu to quit.

When you leave a game, the launcher takes your best score from that session (finished games
or the one in progress). If it makes the game's top 10, you enter three initials (type them
or use UP/DOWN, ENTER to save, ESC to skip). Each game's high scores appear in its panel in
the menu. They are kept in `leaderboard.db` at the repo root, which git ignores and which is
created readable only by your user. Delete the file to reset every board.

Each game is also a standalone script, so you can run one directly. Scores are only
recorded through the launcher:

```bash
python games/moon-landing/moon_landing.py
```

## Games

| Game | Folder |
|---|---|
| 2-to-the-N | `games/two-to-the-n/` |
| Brick Bash | `games/brick-bash/` |
| Bubby Trubby | `games/bubby-trubby/` |
| Flaming Finger | `games/flaming-finger/` |
| Jelly Jet | `games/jelly-jet/` |
| Line Claim | `games/line-claim/` |
| Moon Landing | `games/moon-landing/` |
| Rock Drift | `games/rock-drift/` |

## Layout

```
banner.txt           ASCII logo (also at the top of this README)
LICENSE              MIT
launcher.py          menu; finds games by their game.toml and runs each in its own process
leaderboard.py       high-score storage (SQLite); used only by the launcher
leaderboard.db       created on first run; untracked, owner-only
requirements.txt     every Python dependency (the only place to add one)
environment.yml      conda env: Python + pip install -r requirements.txt
games/
  brick-bash/
    game.toml        manifest read by the launcher
    brick_bash.py
  bubby-trubby/
    game.toml
    bubby_trubby.py
  flaming-finger/
    game.toml
    flaming_finger.py
  jelly-jet/
    game.toml
    jelly_jet.py
  line-claim/
    game.toml
    line_claim.py
  moon-landing/
    game.toml
    moon_landing.py
  rock-drift/
    game.toml
    rock_drift.py
  two-to-the-n/
    game.toml
    two_to_the_n.py
```

## Adding a game

1. Create `games/<slug>/` with the game's code. The game must run on its own as
   `python <entry>`.
2. Add `games/<slug>/game.toml`:

   ```toml
   name = "Moon Landing"                 # required: menu title
   entry = "moon_landing.py"             # required: script path relative to the folder
   description = "One or two sentences." # optional

   [controls]                            # optional: listed in this order
   "LEFT / RIGHT" = "rotate"
   "ESC" = "back to arcade"
   ```

3. Run `python launcher.py --list`. It prints every game the menu will show and the
   reason for any folder it skipped, and exits non-zero if something was skipped.

The launcher runs each game with the launcher's own Python interpreter, with the game's
folder as the working directory. A game crash prints its traceback to the terminal and
leaves the menu running. Conventions for games:

- **ESC quits.** Exiting the process is how you get back to the menu.
- **Report a score on exit.** To get a leaderboard, print `BUNCLE_SCORE <n>` (a positive
  integer, the session's best) on its own line to stdout just before exiting. The launcher
  captures stdout to read it and echoes the rest. Games never touch the database, so they
  still run standalone.
- **Find files relative to the script.** Load assets with
  `Path(__file__).parent / "assets" / ...` so the game works from any directory.
- **Dependencies go in `requirements.txt`.** `environment.yml` reads from it. After adding
  one, update an existing env with `pip install -r requirements.txt`.

## License

MIT. See [LICENSE](LICENSE).
