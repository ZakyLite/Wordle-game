import os
import random
import re
import threading
import tkinter as tk
import unicodedata
import urllib.request

URLS = {
    "en": "https://raw.githubusercontent.com/charlesreid1/five-letter-words/master/sgb-words.txt",
    "fr": "https://raw.githubusercontent.com/words/an-array-of-french-words/master/index.json",
}
HERE = os.path.dirname(os.path.abspath(__file__))

BG, GREEN, YELLOW, GREY = "#121213", "#538d4e", "#b59f3b", "#3a3a3c"
KEY_IDLE, EDGE, EDGE_TYPED = "#818384", "#565758", "#878a8c"
ROWS = {
    "en": ["qwertyuiop", "asdfghjkl", "zxcvbnm"],
    "fr": ["azertyuiop", "qsdfghjklm", "wxcvbn"],
}
TEXT = {
    "en": {"short": "Not enough letters", "unknown": "Not in word list",
           "win": "You got it!", "lose": "The word was ", "again": "Enter: play again"},
    "fr": {"short": "Trop court", "unknown": "Mot inconnu",
           "win": "Bravo !", "lose": "Le mot etait ", "again": "Entree : rejouer"},
}


# lowercase, drop accents, return "" if anything odd is left (hyphens, oe ligature...)
def fold(word):
    nfd = unicodedata.normalize("NFD", word.lower())
    base = "".join(c for c in nfd if not unicodedata.combining(c))
    return base if base.isascii() and base.isalpha() else ""


# grab the raw file, a user agent avoids the occasional 403
def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "wordle-py/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


# disk cache first so the network is only needed once per language
def load_words(lang):
    path = os.path.join(HERE, f"words_{lang}.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            words = [w.strip() for w in f if len(w.strip()) == 5]
        if words:
            return words

    # txt list and json array both split fine on whitespace, quotes, commas and brackets
    tokens = re.split(r'[\s",\[\]]+', download(URLS[lang]))
    words = sorted({f for f in map(fold, tokens) if len(f) == 5})
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(words))
    return words


# 0 absent, 1 present, 2 correct; spare keeps duplicate letters honest
def score(guess, answer):
    res = [0] * 5
    spare = {}
    for i in range(5):
        if guess[i] == answer[i]:
            res[i] = 2
        else:
            spare[answer[i]] = spare.get(answer[i], 0) + 1
    for i in range(5):
        if res[i] == 0 and spare.get(guess[i], 0) > 0:
            res[i] = 1
            spare[guess[i]] -= 1
    return res


def color_of(s):
    return GREEN if s == 2 else YELLOW if s == 1 else GREY


class Wordle:
    # builds the window, the tile grid and kicks off the first download
    def __init__(self, root):
        self.root = root
        root.title("Wordle")
        root.configure(bg=BG)
        root.resizable(False, False)

        self.pools = {}
        self.lang = "en"
        self.valid = set()
        self.answer = ""
        self.guesses = []
        self.cur = ""
        self.key_state = {}
        self.over = False
        self.loading = True
        self.worker = None

        top = tk.Frame(root, bg=BG)
        top.pack(pady=(14, 4))
        tk.Label(top, text="WORDLE", bg=BG, fg="white",
                 font=("Helvetica", 24, "bold")).pack(side="left", padx=14)
        self.lang_btns = {}
        for code in ("en", "fr"):
            b = tk.Label(top, text=code.upper(), width=4, bg=GREY, fg="white",
                         font=("Helvetica", 12, "bold"), cursor="hand2")
            b.bind("<Button-1>", lambda e, c=code: self.start(c))
            b.pack(side="left", padx=3)
            self.lang_btns[code] = b

        grid = tk.Frame(root, bg=BG)
        grid.pack(pady=8)
        self.tiles = []
        for r in range(6):
            row = []
            for c in range(5):
                t = tk.Label(grid, text="", width=2, height=1, bg=BG, fg="white",
                             font=("Helvetica", 26, "bold"), bd=0,
                             highlightthickness=2, highlightbackground=EDGE)
                t.grid(row=r, column=c, padx=3, pady=3, ipadx=8, ipady=4)
                row.append(t)
            self.tiles.append(row)

        self.msg = tk.Label(root, text="", bg=BG, fg="white", font=("Helvetica", 14), height=2)
        self.msg.pack()
        self.kb_frame = tk.Frame(root, bg=BG)
        self.kb_frame.pack(pady=(0, 16), padx=10)
        self.key_labels = {}

        root.bind("<Key>", self.on_key)
        root.focus_set()
        self.start("en")

    # tears down and rebuilds the on-screen keyboard (azerty vs qwerty)
    def build_keyboard(self):
        for w in self.kb_frame.winfo_children():
            w.destroy()
        self.key_labels = {}
        for i, letters in enumerate(ROWS[self.lang]):
            row = tk.Frame(self.kb_frame, bg=BG)
            row.pack(pady=2)
            labels = list(letters)
            if i == 2:
                labels = ["ENTER"] + labels + ["DEL"]
            for k in labels:
                wide = len(k) > 1
                b = tk.Label(row, text=k.upper(), bg=KEY_IDLE, fg="white", cursor="hand2",
                             width=6 if wide else 3, height=2,
                             font=("Helvetica", 9 if wide else 12, "bold"))
                b.pack(side="left", padx=2)
                b.bind("<Button-1>", lambda e, key=k: self.press(key))
                self.key_labels[k] = b

    # new game; the download runs in a thread so the window doesn't freeze
    def start(self, lang):
        if self.worker and self.worker.is_alive():
            return
        self.loading = True
        self.msg.config(text="Loading dictionary...")
        if lang not in self.pools:
            def work():
                try:
                    self.pools[lang] = load_words(lang)
                except Exception:
                    pass
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
        self.root.after(100, lambda: self.finish_start(lang))

    # polls the worker, then picks an answer once the pool is there
    def finish_start(self, lang):
        if self.worker and self.worker.is_alive():
            self.root.after(100, lambda: self.finish_start(lang))
            return
        if not self.pools.get(lang):
            self.msg.config(text="Could not load dictionary (check connection)")
            self.loading = False
            return
        self.lang = lang
        pool = self.pools[lang]
        self.valid = set(pool)
        self.answer = random.choice(pool)
        self.guesses, self.cur, self.over = [], "", False
        self.key_state = {}
        self.loading = False
        self.build_keyboard()
        self.refresh()
        self.msg.config(text="")

    # physical keyboard: enter, backspace, tab for language, letters (accents get folded)
    def on_key(self, e):
        if e.keysym == "Return":
            self.press("ENTER")
        elif e.keysym == "BackSpace":
            self.press("DEL")
        elif e.keysym == "Tab":
            self.start("fr" if self.lang == "en" else "en")
        elif e.char:
            c = fold(e.char)
            if len(c) == 1:
                self.press(c)

    # single entry point for both the on-screen and the real keyboard
    def press(self, key):
        if self.loading:
            return
        if key == "ENTER":
            self.submit()
        elif key == "DEL":
            self.cur = self.cur[:-1] if not self.over else self.cur
        elif not self.over and len(self.cur) < 5:
            self.cur += key
        self.refresh()

    # a guess only counts if it's a real word from the downloaded list
    def submit(self):
        t = TEXT[self.lang]
        if self.over:
            self.start(self.lang)
            return
        if len(self.cur) < 5:
            self.msg.config(text=t["short"])
            return
        if self.cur not in self.valid:
            self.msg.config(text=t["unknown"])
            return

        res = score(self.cur, self.answer)
        for ch, s in zip(self.cur, res):
            self.key_state[ch] = max(self.key_state.get(ch, -1), s)
        self.guesses.append(self.cur)
        self.msg.config(text="")
        if self.cur == self.answer:
            self.over = True
            self.msg.config(text=f"{t['win']}  ({t['again']})")
        elif len(self.guesses) == 6:
            self.over = True
            self.msg.config(text=f"{t['lose']}{self.answer.upper()}  ({t['again']})")
        self.cur = ""

    # repaint everything from the current state, cheap enough to do on every key
    def refresh(self):
        for code, b in self.lang_btns.items():
            b.config(bg=GREEN if code == self.lang else GREY)
        for r in range(6):
            for c in range(5):
                t = self.tiles[r][c]
                if r < len(self.guesses):
                    col = color_of(score(self.guesses[r], self.answer)[c])
                    t.config(text=self.guesses[r][c].upper(), bg=col, highlightbackground=col)
                elif r == len(self.guesses) and c < len(self.cur):
                    t.config(text=self.cur[c].upper(), bg=BG, highlightbackground=EDGE_TYPED)
                else:
                    t.config(text="", bg=BG, highlightbackground=EDGE)
        for k, b in self.key_labels.items():
            st = self.key_state.get(k, -1)
            b.config(bg=KEY_IDLE if st < 0 else color_of(st))


if __name__ == "__main__":
    app_root = tk.Tk()
    Wordle(app_root)
    app_root.mainloop()
