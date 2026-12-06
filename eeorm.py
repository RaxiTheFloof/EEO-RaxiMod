"""eeorm: Python API for Everybody Edits Offline: RaxiMod v0.0

How it works: your script listens on a localhost port and the game connects to it.
In the game, open a level, then use OPTIONS > Python API (default port 5757),
or type  /api 5757  in chat. Start order does not matter; the game retries every 2 s.

    import eeorm as game

    game.connect(5757)                  # waits for the game
    game.fgplace(7, 78, 9)              # or game.fgplace((7, 78), 9)
    game.bgplace(13, 76, 718)
    game.mplace(fg=[[5, 6, 9], [6, 6, 9]], bg=[[5, 7, 718]])

    game.textplace(1, 1, "Hello World! Red Text.", 0xFF0000, 200)
    game.fgplace(1, 2, 385, "This is a sign.", variant=2)
    game.fgplace(1, 3, 1806, "This is cool!", 0xFF0000, 0x00FF00, 0x0000FF)  # text, background, glow
    game.fgplace(1, 4, 77, "C#4")       # piano; or the MIDI number 61
    game.fgplace(1, 5, 361, rotation=1) # any rotatable block
    game.bgplace(2, 2, 2401, color="#FF8800", rotation=1)  # colourable shadow background, turned a quarter
    # infinite worlds: coordinates may go far beyond 32 bits (up to about 4.5 quadrillion blocks each way)

    game.getbrick(1, 1)                 # also getbrickdata / getblockdata; shadow backgrounds report
                                        # bgcolor and bgrotation
    game.pos(); game.setpos(50.0, 70.0) # block coordinates; add a player index for fake players
    game.isgod(0); game.god(True)
    game.kill(0); game.isdying(0)
    game.skin(0); game.setskin(12, 0)
    game.name(0); game.setname("newname", 0)
    game.deathcount                     # deaths of your player in this level
    game.coins(0); game.totalcoins(1)   # 0 coins, 1 blue, 2 green, 3 purple, 4 orange
    game.worldinfo()

Player index 0 is you; 1 and up are fake players.
Calls that hit an error raise eeorm.GameError. Use mplace() for large builds:
one mplace() is far faster than thousands of single calls.
"""
import itertools
import json
import socket
import time

_POLICY = (b'<?xml version="1.0"?><cross-domain-policy>'
           b'<allow-access-from domain="*" to-ports="%d"/></cross-domain-policy>\x00')
_server = None
_conn = None
_buffer = b''
_port = 5757


class GameError(Exception):
    pass


def connect(port=5757, timeout=None):
    """Listen on 127.0.0.1:port and wait for the game to connect."""
    global _server, _conn, _buffer, _port
    close()
    _port = port
    _server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    _server.bind(('127.0.0.1', port))
    _server.listen(5)
    deadline = None if timeout is None else time.time() + timeout
    while True:
        _server.settimeout(0.5)
        if deadline is not None and time.time() > deadline:
            raise TimeoutError('the game did not connect')
        try:
            conn, _ = _server.accept()
        except socket.timeout:
            continue
        conn.settimeout(5)
        data = b''
        try:
            while not (data.endswith(b'\n') or data.endswith(b'\x00')):
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
        except OSError:
            pass
        if data.startswith(b'<policy-file-request/>'):
            conn.sendall(_POLICY % port)
            conn.close()
            continue
        if b'raximod' in data:
            conn.settimeout(30)
            _conn, _buffer = conn, b''
            return
        conn.close()


def close():
    global _server, _conn
    for s in (_conn, _server):
        if s is not None:
            s.close()
    _server = _conn = None


def _call(op, *args):
    global _buffer
    if _conn is None:
        raise GameError('not connected; call connect(port) first')
    _conn.sendall((json.dumps({'op': op, 'args': list(args)}) + '\n').encode('ascii'))
    while b'\n' not in _buffer:
        chunk = _conn.recv(65536)
        if not chunk:
            raise GameError('the game closed the connection')
        _buffer += chunk
    line, _buffer = _buffer.split(b'\n', 1)
    reply = json.loads(line.decode('utf-8'))
    if not reply.get('ok'):
        raise GameError(reply.get('error', 'unknown error'))
    return reply.get('result')


# ------------------------------------------------------------------ blocks
_NOTES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}


def _note(value):
    """'C#4' or a MIDI number (61) -> the game's piano note (C3 = 0)."""
    if isinstance(value, str):
        name = value.strip().upper()
        semitone = _NOTES[name[0]]
        rest = name[1:]
        if rest.startswith('#'):
            semitone, rest = semitone + 1, rest[1:]
        elif rest.startswith('B'):
            semitone, rest = semitone - 1, rest[1:]
        value = 12 * (int(rest) + 1) + semitone
    note = int(value) - 48
    if not -27 <= note <= 60:
        raise ValueError('piano notes run from A0 to C8')
    return note


def _properties(block_id, args, variant, rotation, extra):
    props = {}
    if block_id == 1000:
        text, color, wrap = (list(args) + ['', 0xFFFFFF, 200][len(args):])[:3]
        props = {'text': str(text), 'text_color': '#%06X' % color, 'wraplength': int(wrap)}
    elif block_id == 385:
        props = {'text': str(args[0]) if args else '', 'signtype': int(variant)}
    elif block_id == 1806:
        text, fg, bg, glow = (list(args) + ['', 0xFFFFFF, 0x000000, 0x000000][len(args):])[:4]
        props = {'text': str(text), 'signtype': int(fg), 'rotation': int(bg), 'target': int(glow)}
    elif block_id == 77:
        props = {'rotation': _note(args[0] if args else 48)}
    elif args:
        props = {'rotation': int(args[0])}
    if rotation is not None:
        props['rotation'] = int(rotation)
    props.update(extra)
    return props


def _split(x, rest):
    if isinstance(x, (tuple, list)):
        return int(x[0]), int(x[1]), list(rest)
    return int(x), int(rest[0]), list(rest[1:])


def _place(layer, x, rest, variant, rotation, extra):
    x, y, rest = _split(x, rest)
    block_id = int(rest[0])
    return _call('place', [layer, x, y, block_id, _properties(block_id, rest[1:], variant, rotation, extra)]) == 1


def fgplace(x, *rest, variant=0, rotation=None, **extra):
    """fgplace(x, y, id, *data) or fgplace((x, y), id, *data). False if outside the world."""
    return _place(0, x, rest, variant, rotation, extra)


def bgplace(x, *rest, variant=0, rotation=None, **extra):
    return _place(1, x, rest, variant, rotation, extra)


def textplace(x, y, text, color=0xFFFFFF, wraplength=200):
    return fgplace(x, y, 1000, text, color, wraplength)


def mplace(fg=(), bg=(), chunk=500):
    """Place many blocks. Each entry is [x, y, id, *data]. Returns how many were placed."""
    items = []
    for layer, entries in ((0, fg), (1, bg)):
        for e in entries:
            block_id = int(e[2])
            items.append([layer, int(e[0]), int(e[1]), block_id, _properties(block_id, e[3:], 0, None, {})])
    it = iter(items)
    done = 0
    while True:
        part = list(itertools.islice(it, chunk))
        if not part:
            return done
        done += _call('place', *part)


def getbrick(x, y=None):
    if y is None:
        x, y = x
    return _call('getblock', x, y)


getbrickdata = getblockdata = getbrick


# ------------------------------------------------------------------ players and world
def pos(player=0):
    return _call('pos', player)


position = pos


def setpos(x, y, player=0):
    return _call('setpos', player, float(x), float(y))


def isgod(player=0):
    return _call('isgod', player)


def god(state, player=0):
    return _call('god', player, bool(state))


def kill(player=0):
    return _call('kill', player)


def skin(player=0):
    return _call('skin', player)


def setskin(skin_id, player=0):
    return _call('setskin', player, int(skin_id))


def name(player=0):
    return _call('name', player)


def setname(new_name, player=0):
    return _call('setname', player, str(new_name))


def isdying(player=0):
    return _call('isdying', player)


def coins(kind=0, player=0):
    """Coins collected. kind: 0 coins, 1 blue, 2 green, 3 purple, 4 orange."""
    return _call('coins', player, kind)


def totalcoins(kind=0):
    """Coins in the level, same kinds as coins()."""
    return _call('totalcoins', kind)


def worldinfo():
    """dict with name, owner, description, width, height, info and infinite."""
    return _call('worldinfo')


def __getattr__(attribute):
    if attribute == 'deathcount':
        return _call('deaths', 0)
    raise AttributeError(attribute)
