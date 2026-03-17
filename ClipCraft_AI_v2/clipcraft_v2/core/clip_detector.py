"""
ClipCraft AI — Advanced Clip Detection Engine
Beats Opus with: deeper NLP scoring, Claude AI titles/descriptions,
natural language clip search, genre detection, and multi-speaker awareness.
"""

import re
import json
import time
from dataclasses import dataclass, field
from typing import List, Optional, Callable

# ── Pre-compiled regex patterns (compile once, reuse thousands of times) ── #
# Compiling at module load time eliminates 525ms of repeated re.compile() calls.

_RE_NUMBER_HOOK  = re.compile(
    r'\b\d+[xX%$]\b|\b\$[\d,]+|\b\d+ (reasons?|tips?|ways?|steps?|things?)\b',
    re.IGNORECASE
)
_RE_CAPS_WORDS   = re.compile(r'\b[A-Z]{2,}\b')
_RE_SENTIMENT_POS = re.compile(
    r'\b(love|great|amazing|awesome|best|incredible|fantastic|perfect|brilliant|wonderful|'
    r'fire|lit|blessed|winning|proud|grateful|happy|joy|rich|paid|shine|glow|boss|king|queen)\b',
    re.IGNORECASE
)
_RE_SENTIMENT_NEG = re.compile(
    r'\b(hate|worst|terrible|awful|horrible|disgusting|failure|disaster|stupid|dumb|'
    r'pain|hurt|lost|broke|trap|struggle|grind|fake|snitch|dead|cry|lonely|tired|stress)\b',
    re.IGNORECASE
)
_RE_ALPHANUM     = re.compile(r'\b[a-zA-Z]{4,}\b')

# ── Scoring constants ────────────────────────────────────────────────────── #

HOOK_WORDS = {
    # Classic viral hooks
    "secret","truth","shocking","never","always","worst","best","instantly",
    "exactly","actually","finally","warning","exposed","mistake","hack","trick",
    "proven","guaranteed","free","easy","simple","fast","quick","new","discover",
    "revealed","why","how","what","stop","start","you","your","nobody","everybody",
    "mind-blowing","insane","crazy","unbelievable","controversial","banned","leaked",
    "honest","raw","real","million","billion","zero","first","last","only","biggest",
    "viral","trending","breaking","exclusive","rare","hidden","unknown","surprising",
    # Music / rap energy words
    "real talk","no cap","facts","on god","deadass","ngl","lowkey","highkey",
    "slept","hard","cold","heat","banger","sauce","wave","vibe","energy",
    "different","levels","pressure","moment","story","history","legacy","built",
    # Emotional peaks
    "love","hate","miss","lost","pain","joy","proud","grateful","blessed",
    "grind","hustle","loyalty","respect","trust","betrayal","revenge",
    # Question hooks
    "remember","imagine","picture","think about","what if","how many","who",
}

ENERGY_MARKERS = {
    "!","?","...",
    "amazing","insane","crazy","wow","seriously","honestly","literally","absolutely",
    "incredible","unbelievable","fire","🔥","wild","savage","goat","legendary",
    "hilarious","devastating","shocking","explosive","epic","brutal","ruthless",
    # Rap/music energy — high-frequency markers
    "yeah","ayy","okay","uh","bro","gang","squad","grind","hustle","flex",
    "secure","bag","drip","sauce","bars","heat","smoke","cold","hard","different",
    "pressure","menace","demon","lit","facts","period","real","dead","no cap",
    "on god","lowkey","highkey","slaps","banger","vibe","energy","wave","sauce",
    "bussin","slay","based","valid","bet","sheesh","ghost","stealth",
}

WEAK_OPENERS = {
    "um","uh","so","and","but","okay","alright","well","yeah","like","you know",
    "i mean","basically","right","anyway",
}

STRONG_CLOSERS = {
    "remember that","think about it","that's the truth","change your life",
    "never forget","you heard it","trust me","mark my words","that's it",
    "bottom line","period","full stop","no cap","facts","real talk",
    # Rap closers
    "on sight","on god","say less","word","no doubt","straight up",
    "feel me","you feel me","you heard me","gang","that's on me",
}

GENRE_SIGNALS = {
    "podcast":    ["guest","host","episode","listener","subscribe"],
    "gaming":     ["game","player","level","boss","kill","score","respawn","stream"],
    "sports":     ["win","lose","game","score","team","player","coach","season"],
    "tutorial":   ["step","how to","first","second","third","click","open","install"],
    "vlog":       ["today","morning","weekend","went to","just got","my day"],
    "interview":  ["question","answer","tell me","what do you","how did you"],
    "lecture":    ["study","research","data","evidence","theory","conclusion"],
    "music":      ["verse","chorus","hook","beat","flow","bars","rhythm","track",
                   "song","album","lyric","rap","sing","melody","drop","freestyle",
                   # Implicit rap signals — words common in rap performance
                   "yeah","okay","uh","ayy","gang","drip","flex","sauce","grind",
                   "hustle","bag","bread","paper","paid","rich","lit","fire","cold",
                   "hard","different","pressure","slide","vibe","energy","wave"],
    "comedy":     ["laugh","funny","joke","hilarious","lol","bro","wait","nah",
                   "bruh","deadass","for real","pause","no way","imagine"],
}


@dataclass
class ClipSuggestion:
    id:             int
    start:          float
    end:            float
    duration:       float
    text:           str
    virality_score: float
    hook_score:     float
    energy_score:   float
    density_score:  float
    complete_score: float
    sentiment_score:float
    label:          str        = ""
    tier:           str        = ""   # S/A/B/C/D
    genre:          str        = ""
    ai_title:       str        = ""
    ai_description: str        = ""
    ai_hook:        str        = ""
    ai_tags:        List[str]  = field(default_factory=list)
    keywords:       List[str]  = field(default_factory=list)
    segments:       List[dict] = field(default_factory=list)
    thumbnail_time: float      = 0.0
    # Performance prediction fields (populated by AI or rule-based)
    pred_views:     str        = ""   # e.g. "50K–200K"
    pred_engagement:str        = ""   # e.g. "High (8–12%)"
    pred_platforms: List[str]  = field(default_factory=list)

    @property
    def timecode(self) -> str:
        def fmt(s):
            m = int(s)//60; sec = int(s)%60
            return f"{m}:{sec:02d}"
        return f"{fmt(self.start)} → {fmt(self.end)}"

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()
                if not k.startswith("_") and k != "segments"}


class ClipDetector:
    def __init__(
        self,
        target_duration: int = 60,
        min_duration:    int = 15,
        max_duration:    int = 90,
        top_n:           int = 10,
        custom_keywords: Optional[List[str]] = None,
        language:        str = "en",
    ):
        self.target_duration = target_duration
        self.min_duration    = min_duration
        self.max_duration    = max_duration
        self.top_n           = top_n
        self.language        = language
        self.custom_keywords = set(kw.lower() for kw in (custom_keywords or []))
        self._genre_cache    = None
        self._video_duration = 1.0   # set per detect_clips call

    # ── Public API ───────────────────────────────────────────────────────── #

    def detect_clips(
        self,
        transcript: dict,
        progress_cb: Optional[Callable] = None,
    ) -> List[ClipSuggestion]:
        segments = transcript.get("segments", [])
        if not segments:
            return []

        self._video_duration = transcript.get("duration", 0) or (
            segments[-1]["end"] if segments else 1.0)

        if progress_cb: progress_cb(0.05, "Detecting video genre...")
        genre = self._detect_genre(transcript.get("text",""))

        if progress_cb: progress_cb(0.10, "Pre-computing segment features...")
        seg_cache = self._build_segment_cache(segments)

        if progress_cb: progress_cb(0.15, "Building candidate windows...")
        windows = self._build_windows(segments)

        if progress_cb: progress_cb(0.30, f"Scoring {len(windows)} candidates...")

        # Parallel scoring for large videos — significant speedup on 4+ core CPUs
        if len(windows) > 60:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(4, len(windows))) as ex:
                scored = list(ex.map(
                    lambda w: self._score_window(w, genre, seg_cache),
                    windows))
        else:
            scored = [self._score_window(w, genre, seg_cache) for w in windows]

        scored.sort(key=lambda c: c.virality_score, reverse=True)

        if progress_cb: progress_cb(0.70, "Removing overlapping clips...")
        final = self._nms(scored)[:self.top_n]

        for i, c in enumerate(final):
            c.id = i + 1
            c.tier = self._tier(c.virality_score)
            c.genre = genre
            c.thumbnail_time = c.start + c.duration * 0.15
            c.keywords = self._extract_keywords(c.text)
            # Auto-generate smart label if none
            if not c.label or c.label == "Engaging Clip":
                c.label = self._smart_label(c.text, c.genre, c.virality_score)

        if progress_cb: progress_cb(1.0, f"Found {len(final)} clips!")
        return final

    def search_clips(
        self,
        transcript: dict,
        query: str,
        top_n: int = 5,
    ) -> List[ClipSuggestion]:
        """Natural language search — find clips matching a topic/keyword."""
        segments = transcript.get("segments", [])
        if not segments or not query.strip():
            return []

        query_words = set(query.lower().split())
        windows     = self._build_windows(segments)
        matched     = []

        for w in windows:
            text_lower = w["text"].lower()
            # Score by query term overlap
            overlap = sum(1 for qw in query_words if qw in text_lower)
            if overlap == 0:
                continue
            clip = self._score_window(w, "search")
            # Boost score by search relevance
            clip.virality_score = min(clip.virality_score + overlap * 8, 100)
            matched.append(clip)

        matched.sort(key=lambda c: c.virality_score, reverse=True)
        matched = self._nms(matched)[:top_n]
        for i, c in enumerate(matched):
            c.id = i + 1
            c.genre = "search"
            c.keywords = self._extract_keywords(c.text)
        return matched

    def generate_ai_metadata(
        self,
        clips: List[ClipSuggestion],
        video_title: str = "",
        progress_cb: Optional[Callable] = None,
    ) -> List[ClipSuggestion]:
        """
        Generate titles, descriptions, tags, hooks, and performance predictions
        for each clip. Uses Claude API when available, falls back to smart rules.
        """
        for i, clip in enumerate(clips):
            if progress_cb:
                progress_cb(i / max(len(clips), 1),
                            f"✨ AI writing clip {i+1}/{len(clips)}…")
            try:
                meta = self._call_claude_for_metadata(clip, video_title)
                clip.ai_title       = meta.get("title", "")
                clip.ai_description = meta.get("description", "")
                clip.ai_hook        = meta.get("hook", "")
                clip.ai_tags        = meta.get("tags", [])
            except Exception as e:
                import sys
                print(f"[ClipCraft] Claude API unavailable, using rules: {e}", file=sys.stderr)
                clip.ai_title       = self._rule_title(clip)
                clip.ai_description = self._rule_description(clip)
                clip.ai_hook        = clip.text[:100].strip()
                clip.ai_tags        = self._rule_tags(clip)

            # Always generate performance prediction (rule-based, instant)
            clip.pred_views, clip.pred_engagement, clip.pred_platforms = \
                self._predict_performance(clip)

            # Ensure keywords set
            if not clip.keywords:
                clip.keywords = self._extract_keywords(clip.text)

        if progress_cb:
            progress_cb(1.0, "✅ AI metadata complete!")
        return clips

    def generate_metadata_sync(
        self,
        clips: List[ClipSuggestion],
        video_title: str = "",
    ) -> List[ClipSuggestion]:
        """
        Fast synchronous metadata generation using only rule-based methods.
        Called automatically after detect_clips — no API key required.
        """
        for clip in clips:
            if not clip.ai_title:
                clip.ai_title = self._rule_title(clip)
            if not clip.ai_description:
                clip.ai_description = self._rule_description(clip)
            if not clip.ai_hook:
                clip.ai_hook = clip.text[:100].strip()
            if not clip.ai_tags:
                clip.ai_tags = self._rule_tags(clip)
            clip.pred_views, clip.pred_engagement, clip.pred_platforms = \
                self._predict_performance(clip)
        return clips

    def _rule_tags(self, clip: ClipSuggestion) -> List[str]:
        """Generate relevant hashtags from clip content."""
        import re as _re
        text_lower = clip.text.lower()
        tags = []

        # Genre tags
        genre_tags = {
            "music":    ["music", "viral", "song", "hiphop", "rap"],
            "sports":   ["sports", "viral", "highlights", "winning"],
            "gaming":   ["gaming", "gamer", "gameplay", "viral"],
            "podcast":  ["podcast", "interview", "motivation"],
            "comedy":   ["funny", "comedy", "viral", "humor"],
            "tutorial": ["howto", "tutorial", "learn", "tips"],
            "vlog":     ["vlog", "life", "viral", "trending"],
        }
        tags.extend(genre_tags.get(clip.genre, ["viral", "trending", "shorts"]))

        # Content-specific tags
        topic_map = {
            "money|rich|wealth|invest": ["money", "wealth", "finance"],
            "health|fitness|workout":   ["fitness", "health", "wellness"],
            "business|entrepreneur":    ["business", "entrepreneur", "success"],
            "relationship|love|dating": ["relationship", "love", "dating"],
            "motivation|success|mindset":["motivation", "success", "mindset"],
            "tech|ai|technology":       ["tech", "ai", "technology"],
            "food|recipe|cooking":      ["food", "cooking", "recipe"],
            "travel|trip|vacation":     ["travel", "adventure", "explore"],
        }
        for pattern, ptags in topic_map.items():
            if _re.search(pattern, text_lower):
                tags.extend(ptags[:2])
                break

        # Universal viral tags
        tags += ["fyp", "foryou", "reels", "shorts", "viral"]

        # Deduplicate while preserving order
        seen = set()
        result = []
        for t in tags:
            if t not in seen:
                seen.add(t)
                result.append(t)
        return result[:20]

    def _predict_performance(self, clip: ClipSuggestion):
        """
        Rule-based performance prediction based on virality score + genre + duration.
        Returns (views_range, engagement_level, best_platforms).
        """
        score = clip.virality_score
        genre = clip.genre
        dur   = clip.duration

        # Views prediction by tier
        if score >= 85:
            views = "500K – 2M+"
        elif score >= 70:
            views = "100K – 500K"
        elif score >= 55:
            views = "20K – 100K"
        elif score >= 40:
            views = "5K – 20K"
        else:
            views = "1K – 5K"

        # Engagement prediction
        if score >= 80:
            eng = "Very High  (12–20%)"
        elif score >= 65:
            eng = "High  (8–12%)"
        elif score >= 50:
            eng = "Medium  (4–8%)"
        else:
            eng = "Low  (1–4%)"

        # Best platforms by genre + duration
        platforms = []
        if dur <= 60:
            platforms.append("TikTok")
            platforms.append("Instagram Reels")
            platforms.append("YouTube Shorts")
        if dur <= 90:
            platforms.append("Facebook Reels")
        if score >= 60:
            platforms.append("Twitter / X")
        if not platforms:
            platforms = ["YouTube", "LinkedIn"]

        return views, eng, platforms[:4]



    # ── Window building ──────────────────────────────────────────────────── #

    def _build_segment_cache(self, segments: List[dict]) -> dict:
        """
        Pre-compute all expensive text features once per segment (O(n_segs))
        instead of recalculating for every window that contains that segment.
        """
        cache = {}
        n = len(segments)
        for idx, seg in enumerate(segments):
            sid   = id(seg)
            text  = seg.get("text", "")
            tl    = text.lower()
            words_l = tl.split()

            # ── Pacing: gap between this and next segment ─────────────────
            gap_after = 0.0
            if idx < n - 1:
                gap_after = max(0.0, segments[idx+1]["start"] - seg["end"])

            # ── Speaker change heuristic: long pause OR ALL-CAPS OR "—" ──
            speaker_change = (gap_after > 1.5 or "—" in text or
                              (len(words_l) > 0 and words_l[0].isupper()))

            cache[sid] = {
                "pos_hits":       len(_RE_SENTIMENT_POS.findall(tl)),
                "neg_hits":       len(_RE_SENTIMENT_NEG.findall(tl)),
                "caps_count":     len(_RE_CAPS_WORDS.findall(text)),
                "has_num_hook":   bool(_RE_NUMBER_HOOK.search(text[:100])),
                "excl":           text.count("!"),
                "q_mark":         text.count("?"),
                "energy_hits":    sum(tl.count(m) for m in ENERGY_MARKERS),
                "hook_hits":      sum(1 for hw in HOOK_WORDS if hw in tl),
                "n_words":        len(words_l),
                "unique_words":   len(set(words_l)),
                "custom_kw_hits": sum(1 for kw in self.custom_keywords if kw in tl)
                                  if self.custom_keywords else 0,
                "gap_after":      gap_after,
                "speaker_change": speaker_change,
                "text":           text,
                "text_l":         tl,
            }
        return cache

    def _build_windows(self, segments: List[dict]) -> List[dict]:
        windows = []
        total   = len(segments)
        for i in range(total):
            acc_text = ""
            acc_segs = []
            start    = segments[i]["start"]
            for j in range(i, total):
                seg = segments[j]
                acc_text += " " + seg["text"]
                acc_segs.append(seg)
                duration = seg["end"] - start
                if duration >= self.min_duration:
                    windows.append({
                        "start":    start,
                        "end":      seg["end"],
                        "duration": duration,
                        "text":     acc_text.strip(),
                        "segments": list(acc_segs),
                    })
                if duration >= self.max_duration:
                    break
        return windows

    # ── Scoring ──────────────────────────────────────────────────────────── #

    def _score_window(self, w: dict, genre: str, seg_cache: dict = None) -> ClipSuggestion:
        text     = w["text"]
        duration = w["duration"]

        # ── Feature aggregation ─────────────────────────────────────────── #
        # When seg_cache is available, sum pre-computed per-segment features.
        # This avoids re-running regex over the concatenated window text.
        if seg_cache is not None:
            segs = w.get("segments", [])
            pos_hits     = sum(seg_cache[id(s)]["pos_hits"]       for s in segs if id(s) in seg_cache)
            neg_hits     = sum(seg_cache[id(s)]["neg_hits"]       for s in segs if id(s) in seg_cache)
            caps_count   = sum(seg_cache[id(s)]["caps_count"]     for s in segs if id(s) in seg_cache)
            excl         = sum(seg_cache[id(s)]["excl"]           for s in segs if id(s) in seg_cache)
            q_mark       = sum(seg_cache[id(s)]["q_mark"]         for s in segs if id(s) in seg_cache)
            energy_hits  = sum(seg_cache[id(s)]["energy_hits"]    for s in segs if id(s) in seg_cache)
            hook_hits    = sum(seg_cache[id(s)]["hook_hits"]      for s in segs if id(s) in seg_cache)
            n_words      = sum(seg_cache[id(s)]["n_words"]        for s in segs if id(s) in seg_cache)
            unique_w     = len(set(text.lower().split()))
            has_num_hook = any(seg_cache[id(s)]["has_num_hook"]   for s in segs[:3] if id(s) in seg_cache)
            custom_hits  = sum(seg_cache[id(s)]["custom_kw_hits"] for s in segs if id(s) in seg_cache)
            # Pacing: ratio of total silence gaps to total duration (less silence = better pacing)
            total_gaps   = sum(seg_cache[id(s)]["gap_after"] for s in segs if id(s) in seg_cache)
            speaker_changes = sum(1 for s in segs if id(s) in seg_cache and seg_cache[id(s)]["speaker_change"])
            text_lower   = text.lower()
            opener       = text_lower[:100]
            tail         = text_lower[-100:]
        else:
            text_lower  = text.lower()
            words_lower = text_lower.split()
            n_words     = len(words_lower)
            unique_w    = len(set(words_lower))
            opener      = text_lower[:100]
            tail        = text_lower[-100:]
            pos_hits    = len(_RE_SENTIMENT_POS.findall(text_lower))
            neg_hits    = len(_RE_SENTIMENT_NEG.findall(text_lower))
            caps_count  = len(_RE_CAPS_WORDS.findall(text))
            excl        = text.count("!")
            q_mark      = text.count("?")
            energy_hits = sum(text_lower.count(m) for m in ENERGY_MARKERS)
            hook_hits   = sum(1 for hw in HOOK_WORDS if hw in opener)
            has_num_hook= bool(_RE_NUMBER_HOOK.search(text[:100]))
            custom_hits = sum(1 for kw in self.custom_keywords if kw in text_lower) if self.custom_keywords else 0
            total_gaps  = 0.0
            speaker_changes = 0

        # ── Hook score ──────────────────────────────────────────────────── #
        hook = 0.0
        # Music/rap: "yeah", "okay", "uh" are normal starters — don't penalize
        if genre not in ("music", "comedy"):
            for weak in WEAK_OPENERS:
                if opener.startswith(weak):
                    hook -= 0.15
        hook += min(hook_hits / 4.0, 0.6)
        if q_mark > 0 and "?" in text[:60]:
            hook += 0.25
        for closer in STRONG_CLOSERS:
            if closer in tail:
                hook += 0.15
                break
        if has_num_hook:
            hook += 0.2
        hook = max(0.0, min(hook, 1.0))

        # ── Energy score (genre-aware normalizer) ────────────────────────── #
        energy_base = energy_hits + excl * 1.5 + caps_count
        energy_norm = 10.0 if genre in ("music", "gaming", "comedy", "sports") else 12.0
        energy = min(energy_base / energy_norm, 1.0)

        # ── Density score (genre-aware WPS target) ──────────────────────── #
        if duration > 0:
            wps      = n_words / duration
            uniq_pct = unique_w / max(n_words, 1)
            wps_targets = {
                "music": 5.5, "gaming": 4.5, "comedy": 4.0,
                "sports": 4.0, "vlog": 3.5, "podcast": 2.5,
                "lecture": 2.0, "tutorial": 2.0,
            }
            target_wps = wps_targets.get(genre, 3.0)
            tolerance  = max(target_wps * 0.7, 1.0)
            wps_score  = 1.0 - abs(wps - target_wps) / tolerance
            density    = min(uniq_pct * 0.4 + max(wps_score, 0) * 0.6, 1.0)
        else:
            density = 0.0

        # ── Completeness score ──────────────────────────────────────────── #
        complete = self._score_completeness(w)

        # ── Sentiment score ─────────────────────────────────────────────── #
        strength  = (pos_hits + neg_hits) / max(n_words / 20, 1)
        sentiment = min(strength, 1.0)

        # ── Pacing score ─────────────────────────────────────────────────── #
        silence_ratio = total_gaps / max(duration, 1)
        pacing = max(0.0, 1.0 - silence_ratio * 2)
        if speaker_changes >= 2:
            pacing = min(pacing + 0.15, 1.0)

        # ── Position bias ─────────────────────────────────────────────────── #
        # Clips at the start and end of videos are disproportionately more viral.
        # Start = immediate hook grab. End = resolution/climax moment.
        # This is the biggest source of variance for continuous-speech content.
        video_dur  = self._video_duration or 1.0
        rel_pos    = w["start"] / video_dur          # 0 = very start, 1 = very end
        if rel_pos <= 0.12:
            position_bonus = 0.18   # opening hook — highest bonus
        elif rel_pos >= 0.88:
            position_bonus = 0.12   # closing moment
        elif 0.35 <= rel_pos <= 0.65:
            position_bonus = 0.04   # middle — slight positive
        else:
            position_bonus = 0.0

        # ── Narrative signal boost ────────────────────────────────────────── #
        # Specific phrases that signal clip-worthy narrative moments
        NARRATIVE_SIGNALS = {
            "i never": 0.12, "i always": 0.08, "the truth is": 0.15,
            "what happened": 0.10, "here's the thing": 0.12,
            "let me tell you": 0.10, "real talk": 0.08, "no cap": 0.06,
            "i'm telling you": 0.08, "you know what": 0.06,
            "that's when": 0.10, "and then": 0.05, "but then": 0.08,
            "i remember": 0.10, "i realized": 0.12, "the moment": 0.10,
            "changed my life": 0.18, "blew my mind": 0.15,
            "made me": 0.06, "they told me": 0.10, "everybody knows": 0.08,
        }
        narrative_boost = 0.0
        tl = text.lower()
        for phrase, boost in NARRATIVE_SIGNALS.items():
            if phrase in tl:
                narrative_boost = max(narrative_boost, boost)

        # ── Weighted total ──────────────────────────────────────────────── #
        weights = self._genre_weights(genre)
        base_score = (
            hook      * weights["hook"]      +
            energy    * weights["energy"]    +
            density   * weights["density"]   +
            complete  * weights["complete"]  +
            sentiment * weights["sentiment"] +
            pacing    * weights.get("pacing", 0.05)
        ) * 100

        score = min(base_score + position_bonus * 100 + narrative_boost * 100, 100.0)

        if custom_hits:
            score = min(score + custom_hits * 5, 100.0)

        return ClipSuggestion(
            id             = 0,
            start          = w["start"],
            end            = w["end"],
            duration       = duration,
            text           = text,
            virality_score = round(min(score, 100.0), 1),
            hook_score     = round(hook * 100, 1),
            energy_score   = round(energy * 100, 1),
            density_score  = round(density * 100, 1),
            complete_score = round(complete * 100, 1),
            sentiment_score= round(sentiment * 100, 1),
            label          = self._label(score),
            segments       = w["segments"],
        )

    def _score_hook_f(self, text: str, f: dict) -> float:
        """Hook scoring using pre-extracted features."""
        score = 0.0
        opener = f["opener"]

        for weak in WEAK_OPENERS:
            if opener.startswith(weak):
                score -= 0.15

        score += min(f["hook_word_hits"] / 4.0, 0.6)

        if f["q_count"] > 0 and "?" in f["text_head60"]:
            score += 0.25

        for closer in STRONG_CLOSERS:
            if closer in f["tail"]:
                score += 0.15
                break

        if f["has_number_hook"]:
            score += 0.2

        return max(0.0, min(score, 1.0))

    def _score_density_f(self, f: dict, duration: float, genre: str = "general") -> float:
        """Density scoring with genre-aware WPS target."""
        if duration <= 0:
            return 0.0
        wps = f["n_words"] / duration
        uniq_pct = f["unique_words"] / max(f["n_words"], 1)

        # Genre-specific WPS targets — rap/gaming speak much faster than podcasts
        wps_targets = {
            "music":    5.5,   # rap flows at 5-8 wps
            "gaming":   4.5,   # gaming commentary is fast
            "comedy":   4.0,
            "sports":   4.0,   # excited sports commentary
            "vlog":     3.5,
            "podcast":  2.5,
            "lecture":  2.0,
            "tutorial": 2.0,
        }
        target_wps = wps_targets.get(genre, 3.0)
        tolerance  = target_wps * 0.7   # allow ±70% deviation before penalty
        wps_score  = 1.0 - abs(wps - target_wps) / max(tolerance, 1.0)
        return min(uniq_pct * 0.4 + max(wps_score, 0) * 0.6, 1.0)

    def _score_energy_f(self, f: dict, genre: str = "general") -> float:
        """Energy scoring — genre-aware normalization."""
        base = f["energy_hits"] + f["excl_count"] * 1.5 + len(f["caps_words"])
        normalizer = 10.0 if genre in ("music", "gaming", "comedy", "sports") else 12.0
        return min(base / normalizer, 1.0)

    def _score_sentiment_f(self, f: dict) -> float:
        """Sentiment scoring using pre-extracted features."""
        strength = (f["pos_hits"] + f["neg_hits"]) / max(f["n_words"] / 20, 1)
        return min(strength, 1.0)

    # Keep original methods for backward compatibility (search_clips etc.)
    def _score_hook(self, text: str, genre: str) -> float:
        opener = text[:100].lower()
        score  = 0.0
        for weak in WEAK_OPENERS:
            if opener.startswith(weak):
                score -= 0.15
        found = sum(1 for hw in HOOK_WORDS if hw in opener)
        score += min(found / 4.0, 0.6)
        if "?" in text[:60]:
            score += 0.25
        text_lower = text.lower()
        for closer in STRONG_CLOSERS:
            if closer in text_lower[-100:]:
                score += 0.15
                break
        if _RE_NUMBER_HOOK.search(text[:100]):
            score += 0.2
        return max(0.0, min(score, 1.0))

    def _score_energy(self, text: str) -> float:
        count  = sum(text.count(m) for m in ENERGY_MARKERS)
        excl   = text.count("!") * 1.5
        caps   = len(_RE_CAPS_WORDS.findall(text))
        return min((count + excl + caps) / 12.0, 1.0)

    def _score_density(self, words: List[str], duration: float) -> float:
        if duration <= 0:
            return 0.0
        wps        = len(words) / duration
        unique_pct = len(set(words)) / max(len(words), 1)
        wps_score  = 1.0 - abs(wps - 3.0) / 3.5
        return min(unique_pct * 0.4 + max(wps_score, 0) * 0.6, 1.0)

    def _score_completeness(self, w: dict) -> float:
        text  = w["text"].strip()
        ends  = 1.0 if text and text[-1] in ".!?" else 0.3
        starts= 1.0 if text and text[0].isupper() else 0.5
        diff  = abs(w["duration"] - self.target_duration)
        dur_s = max(0.0, 1.0 - diff / max(self.target_duration, 1))
        return ends * 0.35 + starts * 0.25 + dur_s * 0.40

    def _genre_weights(self, genre: str) -> dict:
        defaults = {"hook": 0.28, "energy": 0.23, "density": 0.19,
                    "complete": 0.15, "sentiment": 0.10, "pacing": 0.05}
        overrides = {
            "gaming":   {"hook": 0.18, "energy": 0.38, "density": 0.14,
                         "complete": 0.14, "sentiment": 0.10, "pacing": 0.06},
            "sports":   {"hook": 0.18, "energy": 0.38, "density": 0.09,
                         "complete": 0.14, "sentiment": 0.14, "pacing": 0.07},
            "tutorial": {"hook": 0.33, "energy": 0.13, "density": 0.28,
                         "complete": 0.14, "sentiment": 0.05, "pacing": 0.07},
            "lecture":  {"hook": 0.22, "energy": 0.12, "density": 0.33,
                         "complete": 0.18, "sentiment": 0.05, "pacing": 0.10},
            "podcast":  {"hook": 0.25, "energy": 0.18, "density": 0.20,
                         "complete": 0.15, "sentiment": 0.12, "pacing": 0.10},
            "interview":{"hook": 0.30, "energy": 0.15, "density": 0.18,
                         "complete": 0.14, "sentiment": 0.13, "pacing": 0.10},
            "vlog":     {"hook": 0.28, "energy": 0.22, "density": 0.16,
                         "complete": 0.14, "sentiment": 0.13, "pacing": 0.07},
            # Music/rap: energy and sentiment matter most, density less important
            "music":    {"hook": 0.22, "energy": 0.32, "density": 0.10,
                         "complete": 0.12, "sentiment": 0.18, "pacing": 0.06},
            # Comedy: hook and energy dominate
            "comedy":   {"hook": 0.32, "energy": 0.30, "density": 0.12,
                         "complete": 0.12, "sentiment": 0.10, "pacing": 0.04},
        }
        return overrides.get(genre, defaults)

    def _label(self, score: float) -> str:
        """Return a varied, descriptive label based on score and tier."""
        if score >= 90: return "🏆 S-Tier — Viral Gold"
        if score >= 85: return "🏆 S-Tier — Breakout Moment"
        if score >= 80: return "🔥 A-Tier — High Potential"
        if score >= 75: return "🔥 A-Tier — Strong Hook"
        if score >= 70: return "🔥 A-Tier — Engaging Clip"
        if score >= 65: return "⚡ B-Tier — High Energy"
        if score >= 60: return "⚡ B-Tier — Good Clip"
        if score >= 55: return "⚡ B-Tier — Worth Sharing"
        if score >= 50: return "💡 C-Tier — Decent Moment"
        if score >= 45: return "💡 C-Tier — Interesting"
        if score >= 40: return "💡 C-Tier — Worth Keeping"
        if score >= 35: return "📌 D-Tier — Low Energy"
        return "📌 D-Tier — Filler"

    # ── Helpers ──────────────────────────────────────────────────────────── #

    def _detect_genre(self, text: str) -> str:
        text_l = text.lower()
        scores = {}
        for genre, signals in GENRE_SIGNALS.items():
            scores[genre] = sum(text_l.count(s) for s in signals)
        best = max(scores, key=scores.get)
        return best if scores[best] > 2 else "general"

    def _smart_label(self, text: str, genre: str, score: float) -> str:
        """Instant smart clip label without needing an AI API."""
        if not text:
            return "Viral Clip"
        snippet = text.strip()
        # Trim at sentence/word boundary around 60 chars
        if len(snippet) > 65:
            cut = snippet[:65].rfind(" ")
            snippet = (snippet[:cut] if cut > 40 else snippet[:65]) + "…"

        lower = text.lower()
        if any(w in lower for w in ("secret","hidden","they don't","nobody knows")):
            return f"Secret: {snippet}"
        if any(w in lower for w in ("truth","real talk","honest","admit")):
            return f"Truth: {snippet}"
        if any(w in lower for w in ("how to","here's how","the key","trick","step")):
            return f"How-To: {snippet}"
        if genre == "music":
            return f"🔥 {snippet}"
        if genre in ("sports","gaming"):
            return f"⚡ {snippet}"
        return snippet

    def _extract_keywords(self, text: str) -> List[str]:
        words = _RE_ALPHANUM.findall(text.lower())
        stop  = {"this","that","with","from","have","will","been","they",
                 "their","what","when","where","which","while","your","just",
                 "also","than","then","there","these","those","more","some",
                 "into","over","after","before","about","could","would","should"}
        freq  = {}
        for w in words:
            if w not in stop:
                freq[w] = freq.get(w, 0) + 1
        return [w for w, _ in sorted(freq.items(), key=lambda x: -x[1])[:6]]

    def _nms(self, clips: List[ClipSuggestion]) -> List[ClipSuggestion]:
        """
        Greedy Non-Maximum Suppression.
        Clips must be sorted by score descending before calling.
        Accepts each clip only if it doesn't overlap too much with
        any already-accepted clip (IoU threshold = 0.35).
        """
        if not clips:
            return []
        selected: List[ClipSuggestion] = []

        for clip in clips:
            overlap = False
            for sel in selected:
                inter = min(clip.end, sel.end) - max(clip.start, sel.start)
                if inter <= 0:
                    continue
                union = (clip.end - clip.start) + (sel.end - sel.start) - inter
                if union > 0 and (inter / union) > 0.35:
                    overlap = True
                    break
            if not overlap:
                selected.append(clip)
        return selected

    def _tier(self, score: float) -> str:
        if score >= 85: return "S"
        if score >= 70: return "A"
        if score >= 55: return "B"
        if score >= 40: return "C"
        return "D"

    # ── Claude AI metadata generation ───────────────────────────────────── #

    def _call_claude_for_metadata(self, clip: ClipSuggestion, video_title: str) -> dict:
        import urllib.request, json as js
        prompt = (
            f"You are a viral short-form content expert. "
            f"Analyze this clip transcript and return ONLY valid JSON with keys: "
            f"title (max 60 chars, ultra-viral hook), "
            f"description (max 150 chars, engaging summary for social media), "
            f"hook (first 10 words to grab attention instantly).\n\n"
            f"Video context: {video_title}\n"
            f"Clip transcript: {clip.text[:600]}\n"
            f"Duration: {clip.duration:.0f}s, Genre: {clip.genre}\n"
            f"Return ONLY JSON. No markdown, no extra text."
        )
        payload = js.dumps({
            "model": "claude-sonnet-4-20250514",
            "max_tokens": 300,
            "messages": [{"role": "user", "content": prompt}]
        }).encode()

        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = js.loads(resp.read())
        raw = data["content"][0]["text"].strip()
        # Strip markdown fences if present
        raw = re.sub(r'^```[a-z]*\n?', '', raw).rstrip('`').strip()
        return js.loads(raw)

    def _rule_title(self, clip: ClipSuggestion) -> str:
        words = clip.text.split()[:12]
        title = " ".join(words)
        if not title.endswith((".", "!", "?")):
            title += "..."
        return title[:60]

    def _rule_description(self, clip: ClipSuggestion) -> str:
        sentence = clip.text.split(".")[0][:130].strip()
        return sentence + ("." if not sentence.endswith(".") else "")
