"""Tastenabfrage per GetAsyncKeyState (kein Tastatur-Hook, nichts wird ins Spiel injiziert).
Kombinationen wie "STRG+UMSCHALT+M" oder "F9" werden unterstuetzt."""
import functools, sys
VK = {"TAB": 0x09, "ESC": 0x1B, "ENTER": 0x0D, "LEER": 0x20, "SPACE": 0x20,
      "STRG": 0x11, "CTRL": 0x11, "UMSCHALT": 0x10, "SHIFT": 0x10, "ALT": 0x12,
      **{f"F{i}": 0x6F + i for i in range(1, 13)},
      **{f"NUM{i}": 0x60 + i for i in range(10)},
      "NUM*": 0x6A, "NUM+": 0x6B, "NUM-": 0x6D, "NUM/": 0x6F, "NUM,": 0x6E,
      "POS1": 0x24, "HOME": 0x24, "ENDE": 0x23, "END": 0x23, "EINFG": 0x2D, "INSERT": 0x2D, "ENTF": 0x2E, "DELETE": 0x2E,
      "BILDAUF": 0x21, "PAGEUP": 0x21, "BILDAB": 0x22, "PAGEDOWN": 0x22, "PAUSE": 0x13, "ROLLEN": 0x91, "SCROLLLOCK": 0x91}

def vk(name):
    n = name.strip().upper()
    if n in VK: return VK[n]
    if len(n) == 1 and n.isalnum(): return ord(n)
    raise ValueError(f"Unbekannte Taste: {name}")

@functools.lru_cache(maxsize=256)
def codes(spec):
    """"STRG+F9" -> Tastencodes; () bei unbekannter Taste."""
    try: return tuple(vk(p.replace("NUMPLUS", "NUM+")) for p in spec.upper().replace("NUM+", "NUMPLUS").split("+"))
    except ValueError: return ()

class Keys:
    def __init__(self):
        self.ok = sys.platform == "win32"
        if self.ok:
            import ctypes; self.u32 = ctypes.windll.user32
        self.prev = {}

    def down(self, code):
        return bool(self.u32.GetAsyncKeyState(code) & 0x8000)

    def pressed(self, spec):
        """True genau einmal beim Druecken der (Kombi-)Taste."""
        if not self.ok: return False
        c = codes(spec)
        if not c: return False
        now = all(self.down(x) for x in c)
        was = self.prev.get(spec, False); self.prev[spec] = now
        return now and not was

    def held(self, spec):
        """Wird die Taste gerade gehalten?"""
        c = codes(spec) if self.ok else (); return bool(c) and all(self.down(x) for x in c)
