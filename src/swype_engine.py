#!/usr/bin/env python3
"""
Context-Aware Swype / Glide-Typing & Next-Word Prediction Engine.

Combines:
  1. Geometric resampled QWERTY path matching
  2. Sentence-start word priors (when starting a new sentence)
  3. Built-in English bigram context transitions (what word follows prev_word)
  4. Persistent local adaptive user language model (~/.config/touch-desktop/swype_user_lm.json)
"""

import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

USER_LM_PATH = Path.home() / ".config" / "touch-desktop" / "swype_user_lm.json"

# Normalized QWERTY key coordinates (x in [0..9.5], y in [0..2])
QWERTY_POS: Dict[str, Tuple[float, float]] = {}
for r_idx, (row, x_off) in enumerate([
    ("qwertyuiop", 0.0),
    ("asdfghjkl", 0.45),
    ("zxcvbnm", 1.35),
]):
    for c_idx, ch in enumerate(row):
        QWERTY_POS[ch] = (x_off + c_idx, float(r_idx))

COMMON_WORDS = (
    "the be to of and a in that have i it for not on with he as you do at this but his by from they we say her she or an will my one all would there their what so up out if about who get which go me when make can like time no just him know take people into year your good some could them see other than then now look only come its over think also back after use two how our work first well way even new want because any these give day most us "
    "are is was were been has had did does doing done going got getting gonna wanna gotta yeah yes yep nope okay ok hey hi hello bye thanks thank please sorry sure right left up down open close start stop run build test fix add make work works working great awesome cool nice love hate really very much more most some many little big small fast slow clean sleek smooth touch screen phone android linux desktop window app apps keyboard swipe swype type typing text box icon icons bar top bottom side slide drag drop tap click button buttons mode switch settings theme dark light font size dpi emoji emojis chat message send help need look looks looking feel feels feeling try trying check checking "
    "today tomorrow tonight morning night now later soon always never maybe probably actually basically literally totally definitely honestly "
    "here where why how what when which whose whom every everyone everything everywhere someone something somewhere anyone anything anywhere "
    "dont cant wont didnt doesnt isnt arent wasnt werent havent hasnt hadnt shouldnt wouldnt couldnt im youre hes shes its were theyre ive youve weve theyve ill youll hell shell well theyll "
    "lol lmao omg haha wow nice sweet sick dope bro dude man guy girl friend friends home house room car game games music video photo picture file files folder terminal code python script repo github update install backup restore "
    "split floating bubble tray menu clipboard sound volume preview card cards edge edges border resize move arrow arrows space enter delete shift voice mic speech "
).split()

FREQ_RANK: Dict[str, int] = {}
for idx, w in enumerate(COMMON_WORDS):
    if w not in FREQ_RANK:
        FREQ_RANK[w] = idx

SENTENCE_STARTERS = {
    "i": 0.55, "the": 0.45, "hey": 0.50, "hi": 0.45, "hello": 0.45, "we": 0.45,
    "you": 0.45, "can": 0.45, "how": 0.45, "what": 0.45, "why": 0.40, "when": 0.40,
    "where": 0.40, "this": 0.45, "that": 0.42, "please": 0.45, "thanks": 0.45,
    "thank": 0.42, "yeah": 0.48, "yes": 0.45, "no": 0.40, "okay": 0.45, "ok": 0.45,
    "so": 0.40, "also": 0.42, "actually": 0.42, "maybe": 0.40, "let": 0.40, "make": 0.40,
    "check": 0.38, "open": 0.38, "try": 0.38, "it": 0.42, "my": 0.42, "just": 0.40,
    "do": 0.40, "did": 0.38, "is": 0.40, "are": 0.40, "looks": 0.38, "awesome": 0.40,
}

# Everyday English bigram context table: prev_word -> ordered list of likely next words
BIGRAMS: Dict[str, List[str]] = {
    "i": ["am", "want", "think", "need", "have", "love", "like", "just", "can", "will", "was", "dont", "know"],
    "you": ["can", "are", "want", "know", "think", "have", "need", "should", "will", "do", "got"],
    "we": ["can", "should", "need", "have", "are", "will", "could", "just", "want"],
    "it": ["is", "was", "works", "looks", "feels", "should", "will", "can", "has", "would"],
    "this": ["is", "looks", "works", "should", "will", "one", "thing", "app", "mode"],
    "that": ["is", "was", "would", "looks", "works", "one", "thing", "should"],
    "want": ["to", "it", "this", "that", "a", "the", "you"],
    "need": ["to", "a", "the", "this", "some", "help", "it"],
    "going": ["to", "on", "back", "up", "down", "out"],
    "gonna": ["be", "do", "try", "make", "get", "go", "have"],
    "wanna": ["be", "do", "try", "make", "get", "go", "see"],
    "have": ["to", "a", "the", "it", "some", "been", "any", "this"],
    "trying": ["to", "out", "it", "this"],
    "able": ["to"],
    "how": ["are", "do", "can", "to", "about", "does", "is", "much"],
    "what": ["is", "are", "do", "about", "if", "you", "happened", "time"],
    "where": ["is", "are", "do", "did", "can", "it"],
    "when": ["i", "you", "we", "it", "the", "this", "is"],
    "can": ["you", "we", "i", "be", "do", "make", "get", "open", "switch"],
    "could": ["you", "we", "i", "be", "do", "make"],
    "would": ["be", "like", "love", "you", "have", "make"],
    "should": ["be", "have", "work", "open", "close", "make", "show"],
    "will": ["be", "do", "make", "work", "open", "show", "have"],
    "make": ["sure", "it", "a", "the", "this", "sense"],
    "thank": ["you", "god"],
    "thanks": ["for", "a", "so", "man", "bro"],
    "let": ["me", "us", "it", "them"],
    "looks": ["great", "good", "awesome", "clean", "sleek", "nice", "like"],
    "in": ["the", "a", "my", "this", "that", "touch", "phone", "desktop"],
    "on": ["the", "my", "this", "android", "linux", "screen", "top"],
    "at": ["the", "least", "all", "this", "home", "night"],
    "to": ["be", "do", "make", "get", "go", "see", "open", "close", "use", "switch", "the", "my"],
    "for": ["the", "a", "me", "you", "this", "that", "now", "sure"],
    "with": ["the", "a", "my", "this", "that", "you", "me", "it"],
    "from": ["the", "my", "this", "here", "there"],
    "of": ["the", "a", "this", "that", "my", "course"],
    "is": ["a", "the", "it", "this", "that", "not", "so", "really", "working", "pretty"],
    "are": ["you", "we", "they", "the", "not", "doing", "working"],
    "was": ["a", "the", "just", "really", "not", "hoping", "thinking"],
    "not": ["sure", "working", "going", "a", "the", "really"],
    "just": ["a", "like", "want", "need", "let", "make", "got", "tried"],
    "pretty": ["good", "cool", "nice", "clean", "awesome", "sure"],
    "really": ["good", "cool", "nice", "great", "like", "want", "love", "need"],
    "so": ["much", "good", "cool", "clean", "i", "that", "it", "we"],
    "switch": ["to", "back", "between", "it"],
    "open": ["up", "the", "a", "it", "my"],
    "close": ["the", "it", "this", "app"],
    "swipe": ["up", "down", "left", "right", "to"],
    "touch": ["screen", "mode", "settings", "keyboard"],
    "recent": ["apps", "view", "screen"],
    "floating": ["app", "window", "icon", "bubble"],
    "split": ["screen", "view"],
    "desktop": ["mode", "screen", "style"],
    "phone": ["mode", "screen", "style"],
}


def _resample(pts: List[Tuple[float, float]], n: int = 20) -> List[Tuple[float, float]]:
    if not pts:
        return [(0.0, 0.0)] * n
    if len(pts) == 1:
        return [pts[0]] * n
    dists = [0.0]
    for i in range(1, len(pts)):
        dx = pts[i][0] - pts[i - 1][0]
        dy = pts[i][1] - pts[i - 1][1]
        dists.append(dists[-1] + math.hypot(dx, dy))
    total = dists[-1]
    if total < 1e-6:
        return [pts[0]] * n
    out: List[Tuple[float, float]] = []
    step = total / (n - 1)
    j = 0
    for i in range(n):
        target = i * step
        while j < len(dists) - 2 and dists[j + 1] < target:
            j += 1
        seg = dists[j + 1] - dists[j]
        t = (target - dists[j]) / seg if seg > 1e-6 else 0.0
        out.append((
            pts[j][0] + (pts[j + 1][0] - pts[j][0]) * t,
            pts[j][1] + (pts[j + 1][1] - pts[j][1]) * t,
        ))
    return out


def _neighbors(ch: str) -> set:
    if ch not in QWERTY_POS:
        return {ch}
    x0, y0 = QWERTY_POS[ch]
    return {k for k, (x, y) in QWERTY_POS.items() if math.hypot(x - x0, y - y0) <= 1.35}


def _word_path(word: str) -> List[Tuple[float, float]]:
    pts = []
    for ch in word:
        p = QWERTY_POS.get(ch)
        if p and (not pts or pts[-1] != p):
            pts.append(p)
    return _resample(pts, 20)


class SwypeDecoder:
    def __init__(self):
        self.buckets: Dict[Tuple[str, str], List[Tuple[str, List[Tuple[float, float]], float]]] = {}
        self.user_unigrams: Dict[str, int] = {}
        self.user_bigrams: Dict[str, Dict[str, int]] = {}
        self._load_user_lm()
        self._load_dictionary()

    def _load_user_lm(self):
        if USER_LM_PATH.is_file():
            try:
                data = json.loads(USER_LM_PATH.read_text(encoding="utf-8"))
                self.user_unigrams = dict(data.get("unigrams", {}))
                self.user_bigrams = {k: dict(v) for k, v in data.get("bigrams", {}).items()}
            except Exception:
                pass

    def _save_user_lm(self):
        try:
            USER_LM_PATH.parent.mkdir(parents=True, exist_ok=True)
            USER_LM_PATH.write_text(
                json.dumps({"unigrams": self.user_unigrams, "bigrams": self.user_bigrams}, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def learn(self, prev_word: Optional[str], word: str):
        """Adaptively learn personal words and (prev_word -> word) context transitions."""
        w = (word or "").strip().lower()
        if not w or not w.isalpha() or len(w) > 20:
            return
        self.user_unigrams[w] = self.user_unigrams.get(w, 0) + 1
        if prev_word:
            pw = prev_word.strip().lower()
            if pw.isalpha():
                d = self.user_bigrams.setdefault(pw, {})
                d[w] = d.get(w, 0) + 1
        self._save_user_lm()

    def _add_word(self, word: str, prior_bonus: float):
        if len(word) < 2 or len(word) > 16 or not word.isalpha():
            return
        w = word.lower()
        if any(c not in QWERTY_POS for c in w):
            return
        key = (w[0], w[-1])
        self.buckets.setdefault(key, []).append((w, _word_path(w), prior_bonus))

    def _load_dictionary(self):
        seen = set()
        for w, rank in FREQ_RANK.items():
            if w not in seen and len(w) >= 2:
                seen.add(w)
                bonus = max(0.05, 0.65 - (rank / 1200.0))
                self._add_word(w, bonus)

        dic = Path("/usr/share/hunspell/en_US.dic")
        if dic.is_file():
            try:
                with dic.open("r", encoding="utf-8", errors="ignore") as f:
                    next(f, None)
                    count = 0
                    for line in f:
                        raw = line.strip().split("/", 1)[0]
                        if not raw or not raw.islower() or not raw.isalpha():
                            continue
                        if raw in seen or len(raw) < 2 or len(raw) > 14:
                            continue
                        seen.add(raw)
                        self._add_word(raw, 0.0)
                        count += 1
                        if count >= 18000:
                            break
            except Exception:
                pass

    def _context_bonus(self, word: str, prev_word: Optional[str]) -> float:
        bonus = 0.0
        # Adaptive user unigram boost
        u_cnt = self.user_unigrams.get(word, 0)
        if u_cnt > 0:
            bonus += min(0.45, 0.12 * math.log1p(u_cnt))

        if not prev_word:
            # Sentence-start prior
            bonus += SENTENCE_STARTERS.get(word, 0.0)
            return bonus

        pw = prev_word.strip().lower()
        # Built-in bigram context boost
        b_list = BIGRAMS.get(pw)
        if b_list and word in b_list:
            rank = b_list.index(word)
            bonus += max(0.35, 0.95 - rank * 0.06)

        # Adaptive user bigram boost (strongest signal for personal phrasing!)
        ub_cnt = self.user_bigrams.get(pw, {}).get(word, 0)
        if ub_cnt > 0:
            bonus += min(1.0, 0.35 * math.log1p(ub_cnt))

        return bonus

    def predict_next(self, prev_word: Optional[str], top_k: int = 4) -> List[str]:
        """Predict the most likely next words given prev_word (or sentence starters if empty)."""
        out: List[str] = []
        if not prev_word:
            return ["I", "The", "Hey", "Can"][:top_k]
        pw = prev_word.strip().lower()
        # User's own learned transitions first
        u_next = self.user_bigrams.get(pw, {})
        for w, _ in sorted(u_next.items(), key=lambda kv: -kv[1]):
            if w not in out:
                out.append(w)
                if len(out) >= top_k:
                    return out
        # Built-in bigram transitions
        for w in BIGRAMS.get(pw, []):
            if w not in out:
                out.append(w)
                if len(out) >= top_k:
                    return out
        # Fallback common connectors
        for w in ("the", "to", "and", "it"):
            if w not in out:
                out.append(w)
                if len(out) >= top_k:
                    break
        return out

    def decode(
        self,
        norm_pts: List[Tuple[float, float]],
        start_ch: str,
        end_ch: str,
        prev_word: Optional[str] = None,
        top_k: int = 4,
    ) -> List[str]:
        if not norm_pts or start_ch not in QWERTY_POS or end_ch not in QWERTY_POS:
            return []
        sample = _resample(norm_pts, 20)
        s_nbrs = _neighbors(start_ch)
        e_nbrs = _neighbors(end_ch)

        scored: List[Tuple[float, str]] = []
        for sc in s_nbrs:
            s_pen = 0.0 if sc == start_ch else 0.45
            for ec in e_nbrs:
                e_pen = 0.0 if ec == end_ch else 0.45
                bucket = self.buckets.get((sc, ec))
                if not bucket:
                    continue
                for word, wpath, bonus in bucket:
                    err = 0.0
                    for i in range(20):
                        dx = sample[i][0] - wpath[i][0]
                        dy = sample[i][1] - wpath[i][1]
                        err += math.hypot(dx, dy)
                    ctx = self._context_bonus(word, prev_word)
                    score = (err / 20.0) + s_pen + e_pen - bonus - ctx
                    scored.append((score, word))

        scored.sort(key=lambda t: t[0])
        out: List[str] = []
        for _, w in scored:
            if w not in out:
                out.append(w)
                if len(out) >= top_k:
                    break
        return out

    def suggest_for_typing(
        self,
        prefix: str,
        prev_word: Optional[str] = None,
        top_k: int = 4,
    ) -> List[str]:
        """Fast (<0.3ms) live prefix completions + 1-edit typo suggestions while typing."""
        p = (prefix or "").strip().lower()
        if not p:
            return self.predict_next(prev_word, top_k=top_k)

        vocab = list(FREQ_RANK.keys())
        for uw in self.user_unigrams:
            if uw not in FREQ_RANK:
                vocab.append(uw)

        scored: List[Tuple[float, str]] = []
        plen = len(p)
        for w in vocab:
            wlen = len(w)
            base_rank = FREQ_RANK.get(w, 400) * 0.0015
            ctx = self._context_bonus(w, prev_word)
            if w == p:
                scored.append((-1.5 + base_rank - ctx, w))
            elif w.startswith(p):
                # Prefer tighter completions & high-frequency words
                scored.append((-0.8 + (wlen - plen) * 0.06 + base_rank - ctx, w))
            elif plen >= 2 and abs(wlen - plen) <= 1:
                # Fast Damerau-Levenshtein <= 1 check (catches transpositions like 'teh'->'the' & 1-char typos)
                if self._edit_dist_le1(p, w):
                    scored.append((0.25 + base_rank - ctx, w))

        scored.sort(key=lambda t: t[0])
        out: List[str] = []
        for _, w in scored:
            if w not in out:
                out.append(w)
                if len(out) >= top_k:
                    break
        return out

    @staticmethod
    def _edit_dist_le1(a: str, b: str) -> bool:
        la, lb = len(a), len(b)
        if abs(la - lb) > 1:
            return False
        if la == lb:
            diffs = [i for i in range(la) if a[i] != b[i]]
            if len(diffs) == 1:
                return True
            if len(diffs) == 2 and diffs[1] == diffs[0] + 1:
                return a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]]
            return False
        # Insertion / deletion of 1 char
        short, long_ = (a, b) if la < lb else (b, a)
        i = j = 0
        skipped = False
        while i < len(short) and j < len(long_):
            if short[i] == long_[j]:
                i += 1
                j += 1
            elif not skipped:
                skipped = True
                j += 1
            else:
                return False
        return True

    # Instant high-confidence autocorrections on Space (matches Android Gboard feel)
    QUICK_FIXES: Dict[str, str] = {
        "i": "I",
        "teh": "the",
        "hte": "the",
        "adn": "and",
        "nad": "and",
        "taht": "that",
        "waht": "what",
        "wrok": "work",
        "jsut": "just",
        "recieve": "receive",
        "becuase": "because",
        "beacuse": "because",
        "thier": "their",
        "yuor": "your",
        "im": "I'm",
        "ive": "I've",
        "ill": "I'll",
        "dont": "don't",
        "cant": "can't",
        "wont": "won't",
        "didnt": "didn't",
        "doesnt": "doesn't",
        "isnt": "isn't",
        "arent": "aren't",
        "wasnt": "wasn't",
        "werent": "weren't",
        "havent": "haven't",
        "hasnt": "hasn't",
        "shouldnt": "shouldn't",
        "wouldnt": "wouldn't",
        "couldnt": "couldn't",
        "youre": "you're",
        "theyre": "they're",
        "thats": "that's",
        "whats": "what's",
        "heres": "here's",
        "theres": "there's",
    }

    def quick_autocorrect(self, word: str) -> Optional[str]:
        return self.QUICK_FIXES.get((word or "").lower())


if __name__ == "__main__":
    dec = SwypeDecoder()
    pts = [QWERTY_POS[c] for c in "to"]
    print("Swype 'to' after 'want' =>", dec.decode(pts, "t", "o", prev_word="want"))
    print("Next after 'thank' =>", dec.predict_next("thank"))
    print("Next after 'looks' =>", dec.predict_next("looks"))
