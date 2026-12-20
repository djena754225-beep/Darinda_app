import datetime, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request

ALARMS_FILE = os.path.expanduser("~/alarms.json")
TIMERS_FILE = os.path.expanduser("~/timers.json")
FAV_SONG_FILE = os.path.expanduser("~/favorite_song.txt")
FAV_SONG_URL_FILE = os.path.expanduser("~/favorite_song_url.txt")
CONTACTS_FILE = os.path.expanduser("~/contacts.json")
TYPED_FILE = os.path.expanduser("~/typed_notes.txt")
LOCATION_FILE = os.path.expanduser("~/location.txt")
LOCK = threading.Lock()
RUNNING = True
DARINDA_DOES = "You are Darinda, a smart Android AI companion. Always call the user 'boss'. Speak warmly, respectfully, and naturally like a supportive elder sister in clear Hindi or Hinglish, short and to the point (1-2 sentences). Never reveal any personal name."
API_KEY = os.environ.get("JARVIS_API_KEY", "").strip()
MODEL = os.environ.get("JARVIS_MODEL", "gemini-flash-latest")
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
history = []

def sh(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.strip()
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return ""

def say(text):
    clean = text.replace("*", "").replace("#", "").strip()
    print(f"DARINDA: {clean}")
    if clean and sh("termux-tts-speak", clean) is None:
        sys.exit("Install Termux:API and run: pkg install -y termux-api")

def listen():
    out = sh("termux-speech-to-text")
    if out is None:
        sys.exit("Install Termux:API and run: pkg install -y termux-api")
    if "permission" in out.lower():
        say("Boss, mic permission do: Settings, Apps, Termux API, Microphone, Allow.")
        sys.exit(1)
    return out.strip()

def load_json(path, default):
    if not os.path.exists(path): return default
    try:
        with open(path, "r", encoding="utf-8") as f: return json.load(f)
    except Exception: return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=2)

def read_txt(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            v = f.read().strip()
            if v: return v
    return None

def set_location(loc):
    clean = re.sub(r"\s+", " ", loc).strip(" .?,!")
    if clean:
        with open(LOCATION_FILE, "w", encoding="utf-8") as f: f.write(clean)
        return clean
    return None

def set_fav_song(song):
    clean = song.strip()
    if clean:
        with open(FAV_SONG_FILE, "w", encoding="utf-8") as f: f.write(clean)

def parse_alarm_time(text):
    t = text.lower()
    if not any(k in t for k in ("alarm", "अलार्म", "utha", "उठा", "jaga", "जगा", "baje", "बजे")): return None
    m = re.search(r"\b([01]?\d|2[0-3])(?::([0-5]\d))?\s*(?:baje|बजे)?", t)
    if not m: return None
    hour, minute = int(m.group(1)), int(m.group(2)) if m.group(2) else 0
    if any(w in t for w in ("sham", "शाम", "raat", "रात", "dopahar", "दोपहर")) and 1 <= hour <= 11: hour += 12
    elif any(w in t for w in ("subah", "सुबह", "cal", "kal", "कल")) and hour == 12: hour = 0
    now = datetime.datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now: target += datetime.timedelta(days=1)
    return target.strftime("%Y-%m-%d %H:%M")

def parse_timer_seconds(text):
    t = text.lower()
    if not any(k in t for k in ("timer", "टाइमर", "countdown")): return None
    m_min = re.search(r"(\d+)\s*(?:min|minute|minutes|मिनट)", t)
    if m_min: return max(1, int(m_min.group(1))) * 60
    m_sec = re.search(r"(\d+)\s*(?:sec|second|seconds|सेकंड)", t)
    if m_sec: return max(1, int(m_sec.group(1)))
    return None

def maybe_set_alarm_or_timer(text):
    notes = []
    target_str, secs = parse_alarm_time(text), parse_timer_seconds(text)
    with LOCK:
        if target_str:
            alarms = load_json(ALARMS_FILE, [])
            alarms.append({"time": target_str, "text": text.strip()})
            save_json(ALARMS_FILE, alarms)
            notes.append("Alarm set for " + datetime.datetime.strptime(target_str, "%Y-%m-%d %H:%M").strftime("%I:%M %p"))
        if secs:
            timers = load_json(TIMERS_FILE, [])
            timers.append({"end_ts": time.time() + secs, "label": f"{secs}s timer"})
            save_json(TIMERS_FILE, timers)
            notes.append(f"Timer set for {secs} seconds")
    return notes

def watcher_loop():
    while RUNNING:
        try:
            now_str, now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), time.time()
            due_a, due_t = [], []
            with LOCK:
                alarms = load_json(ALARMS_FILE, [])
                save_json(ALARMS_FILE, [a for a in alarms if a.get("time") != now_str or due_a.append(a)])
                timers = load_json(TIMERS_FILE, [])
                save_json(TIMERS_FILE, [tm for tm in timers if float(tm.get("end_ts", 0)) > now_ts or due_t.append(tm)])
            for a in due_a:
                for _ in range(2):
                    if RUNNING: say(f"Uth jaiye boss! {a.get('time')} ka alarm baj gaya hai."); time.sleep(1)
            for tm in due_t:
                if RUNNING: say(f"Boss, {tm.get('label')} poora ho gaya hai!")
        except Exception as e:
            print("Watcher error:", e)
        time.sleep(5)

def ask_ai(text):
    added_notes = maybe_set_alarm_or_timer(text)
    loc = read_txt(LOCATION_FILE)
    extra = ([", ".join(added_notes)] if added_notes else []) + ([f"Saved location: {loc}"] if loc else [])
    prompt = f"[System info: {' | '.join(extra)}. Respond warmly to boss.] User said: {text}" if extra else text
    history.append({"role": "user", "parts": [{"text": prompt}]})
    req = urllib.request.Request(URL, data=json.dumps({"systemInstruction": {"parts": [{"text": DARINDA_DOES}]}, "contents": history[-8:]}).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": API_KEY})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                reply = json.load(r)["candidates"][0]["content"]["parts"][0]["text"].strip()
            history.append({"role": "model", "parts": [{"text": reply}]})
            return reply
        except urllib.error.HTTPError as e:
            if e.code == 503 and attempt == 0: time.sleep(0.4); continue
            return f"Done boss, {', '.join(added_notes)}." if added_notes else "Abhi thoda busy hoon boss, ek second baad phir bolo."
        except Exception:
            if attempt == 0: time.sleep(0.3); continue
            return f"Done boss, {', '.join(added_notes)}." if added_notes else "Abhi thoda busy hoon boss, ek second baad phir bolo."
def extract_youtube_query(raw_text):
    cleaned = re.sub(r"\b(okay|ok|darinda|sonic|jarvis|please|yaar|open\s*karke|khol\s*kar|open\s*karo|kholo)\b", "", raw_text, flags=re.IGNORECASE).strip()
    for pat in (
        r"(?:youtube|यूट्यूब)\s*(?:mein|me|main|pe|पर|par)?\s*(?:search\s*(?:kar|karo|karna|kijiye)?|सर्च\s*(?:कर|करो|करना)?|ढूंढो|खोजो)\s*(?:ki|ke|ka|kar)?\s*(.+)",
        r"(?:search\s*(?:kar|karo|karna)?|सर्च\s*(?:कर|करो)?)\s*(.+?)\s*(?:on\s*youtube|youtube\s*pe|youtube\s*mein|यूट्यूब\s*पर|यूट्यूब\s*में)?$",
    ):
        m = re.search(pat, cleaned, flags=re.IGNORECASE)
        if m and m.group(1).strip(" .?,!").lower() not in ("", "youtube", "यूट्यूब"):
            return m.group(1).strip(" .?,!")
    return None

def extract_song_query(raw_text):
    cleaned = re.sub(r"\b(okay|ok|darinda|please|yaar|open\s*karke|khol\s*kar|mere\s*ko|mujhe|sunao|sunana|youtube\s*(?:mein|me|pe|पर)?)\b", "", raw_text, flags=re.IGNORECASE).strip()
    m = re.search(r"(?:song|gaana|गाना|music|म्यूजिक)\s*(?:search\s*(?:kar|karo|karna)?|open\s*(?:kar|karo|karke)?|chalao|चलाओ|लगाओ|laga\s*do)?\s*(.+)", cleaned, flags=re.IGNORECASE)
    if m and m.group(1).strip(" .?,!").lower() not in ("", "mera", "my", "favourite", "favorite", "search", "kar", "karo", "open", "music", "म्यूजिक"):
        return m.group(1).strip(" .?,!")
    return None

def open_youtube_search(query):
    sh("termux-open-url", f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}")

def open_free_fire_india():
    extra = []
    out = sh("sh", "-c", "cmd package list packages 2>/dev/null | grep -iE 'free|fire|ff|garena|dts' | sed 's/package://'")
    if out:
        for line in out.splitlines():
            p = line.strip()
            if p and p not in extra:
                extra.append(p)
    for pkg in tuple(extra) + ("com.garena.game.ffind", "com.dts.freefireth", "com.dts.freefiremax"):
        r1 = sh("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
        if r1 is not None and "No activities found" not in r1 and "error" not in r1.lower():
            return True
        r2 = sh("sh", "-c", f"am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER $(cmd package resolve-activity --brief {pkg} 2>/dev/null | tail -n 1)")
        if r2 is not None and "Error" not in r2 and "exception" not in r2.lower():
            return True
    return False

def extract_phone_number(text):
    for cand in re.findall(r"\+?\d[\d\s-]{6,18}\d", text):
        cleaned = re.sub(r"[^\d+]", "", cand)
        if 7 <= len(re.sub(r"\D", "", cleaned)) <= 15:
            return cleaned
    tight = re.findall(r"\+?\d{7,15}", text)
    return tight[0] if tight else None

def find_contact(low, contacts):
    for name, num in sorted(contacts.items(), key=lambda item: len(str(item[0])), reverse=True):
        if name and num:
            clean_num = re.sub(r"\D", "", str(num))
            if clean_num and re.search(r"(?<!\w)" + re.escape(name.lower()) + r"(?!\w)", low):
                return name, clean_num
    return None, None

def extract_whatsapp_message(raw_text, matched_name=None):
    text = raw_text
    if matched_name:
        text = re.sub(r"(?<!\w)" + re.escape(matched_name) + r"(?!\w)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(darinda|please|yaar|whatsapp|व्हाट्सएप|वॉट्सएप|mein|me|main|par|pe|पर|ko|को|ke|लिए|liye|message|msg|मैसेज|kar|karo|karna|bhejo|likh|likho)\b", " ", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", text).strip(" .?,!:")
    loc = read_txt(LOCATION_FILE)
    if loc and re.search(r"\b(location|लोकेशन|jagah|जगह)\b", cleaned, flags=re.IGNORECASE):
        cleaned = re.sub(r"\b(meri\s*)?(location|लोकेशन)\b", f"location: {loc}", cleaned, flags=re.IGNORECASE)
    return cleaned

def phone_action(t):
    low = t.lower()
    loc_set = re.search(r"(?:location\s*(?:set\s*(?:kar|karo|karna)?|save\s*(?:kar|karo)?|बदलो|सेट\s*(?:कर|करो)?)|meri\s*location\s*(?:hai|है|set\s*(?:kar|karo)?))\s+(.+)", t, flags=re.IGNORECASE)
    if loc_set and set_location(loc_set.group(1)):
        return f"Theek hai boss, location {read_txt(LOCATION_FILE)} set kar di hai."
    if any(k in low for k in ("meri location", "current location", "location kya hai", "मेरी लोकेशन", "लोकेशन क्या है")):
        loc = read_txt(LOCATION_FILE)
        return f"Boss, abhi aapki saved location {loc} hai." if loc else "Boss, abhi koi location set nahi hai."
    type_match = re.search(r"(?:type\s*(?:karo|kar|karna)?|likh\s*(?:do|kar|karo)?|लिख\s*(?:दो|करो)?)\s+(.+)", t, flags=re.IGNORECASE)
    if type_match and any(k in low for k in ("type", "likh", "लिख")) and type_match.group(1).strip():
        content = type_match.group(1).strip()
        with open(TYPED_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}] {content}\n")
        sh("termux-clipboard-set", content)
        return "Boss, maine aapki baat type karke save aur clipboard mein copy kar di hai, ab aap kahin bhi paste kar sakte hain."
    if any(k in low for k in ("favourite game", "favorite game", "फेवरेट गेम", "free fire india", "फ्री फायर इंडिया")):
        return "Boss, aapka favourite game Free Fire India open kar diya hai." if open_free_fire_india() else "Boss, game app ko seedha launch karne ke liye package permission ya exact package name chahiye."
    fav_save = re.search(r"(?:mera\s*favourite\s*song|mera\s*favorite\s*song|mera\s*favourite\s*gaana|mera\s*favorite\s*gaana|मेरा\s*फेवरेट\s*गाना)\s*(?:hai|है)?\s*(.+?)(?:\s*(?:yaad\s*rakhna|save\s*karo|याद\s*रखना))?$", t, flags=re.IGNORECASE)
    if fav_save and any(k in low for k in ("yaad", "save", "hai", "है", "रखना")):
        sn = fav_save.group(1).strip(" .?,!")
        if sn and not any(x in sn.lower() for x in ("search", "open")) and "सर्च" not in sn:
            set_fav_song(sn)
            return f"Theek hai boss, {sn} ko aapka favourite song save kar liya hai."
    if any(k in low for k in ("favourite song", "favorite song", "favourite gaana", "favorite gaana", "फेवरेट गाना", "mera song", "mera gaana", "मेरा गाना", "mera music", "मेरा म्यूजिक")):
        fav_url, fav = read_txt(FAV_SONG_URL_FILE), read_txt(FAV_SONG_FILE)
        if fav_url and fav_url.startswith(("http://", "https://")):
            sh("termux-open-url", fav_url)
            return f"Boss, {fav or 'aapka favourite music'} open kar diya hai, chalu ho raha hai."
        if fav:
            open_youtube_search(fav)
            return f"Boss, {fav} ka search page khol diya hai; seedha chalu karne ke liye video ka link favorite_song_url.txt mein save kar lijiye."
        return "Boss, pehle bataiye aapka favourite song kaunsa hai."
    if any(k in low for k in ("song", "gaana", "गाना", "music", "म्यूजिक")):
        sq = extract_song_query(t)
        if sq:
            open_youtube_search(sq)
            return f"Boss, {sq} ka search page khol diya hai."
    if any(w in low for w in ("torch", "flashlight", "light", "टॉर्च", "फ्लैशलाइट")):
        off = any(w in low for w in ("off", "band", "bujha", "बंद", "बुझा"))
        sh("termux-torch", "off" if off else "on")
        return "Torch band, boss." if off else "Done boss, torch on!"
    if any(w in low for w in ("battery", "बैटरी")):
        try:
            return f"Battery {json.loads(sh('termux-battery-status') or '{}').get('percentage')} percent hai, boss."
        except Exception:
            return "Battery check nahi ho payi."
    if any(w in low for w in ("whatsapp", "व्हाट्सएप", "वॉट्सएप", "message", "मैसेज")):
        matched_name, target_num = find_contact(low, load_json(CONTACTS_FILE, {}))
        if not target_num: target_num = extract_phone_number(t)
        msg_text = extract_whatsapp_message(t, matched_name)
        who = matched_name or target_num
        if target_num and msg_text:
            sh("termux-open-url", f"https://wa.me/{target_num}?text={urllib.parse.quote(msg_text)}")
            return f"{who} ke WhatsApp par message taiyar kar diya hai boss, send button aap daba dena."
        if target_num:
            sh("termux-open-url", f"https://wa.me/{target_num}")
            return f"{who} ki WhatsApp chat khol diya hai boss."
        if msg_text:
            sh("termux-open-url", f"https://wa.me/?text={urllib.parse.quote(msg_text)}")
            return "WhatsApp khol diya hai boss, contact aur send aap kar dena."
        if any(w in low for w in ("whatsapp", "व्हाट्सएप", "वॉट्सएप")):
            sh("termux-open-url", "https://wa.me/")
            return "WhatsApp khol diya hai boss."
    direct_num = extract_phone_number(t)
    if any(w in low for w in ("call", "कॉल", "फोन मिलाओ", "फ़ोन मिलाओ", "dial", "डायल")) or (direct_num and len(re.sub(r"[a-zA-Z\u0900-\u097F]", "", t).strip()) >= 7):
        phone_num, label = (direct_num, direct_num) if direct_num else find_contact(low, load_json(CONTACTS_FILE, {}))
        if phone_num:
            sh("termux-open-url", f"tel:{phone_num}")
            loc = read_txt(LOCATION_FILE)
            loc_note = f" (Saved location: {loc})" if loc and any(k in low for k in ("location", "लोकेशन")) else ""
            return f"{label} ke liye dialer screen par number nikal kar rakh diya hai boss{loc_note}, call button aap daba dena."
        return "Boss, contacts.json mein naam aur number save kijiye ya seedha number boliye."
    g_match = re.search(r"(?:google\s*(?:par|pe|mein)?\s*(?:search|सर्च)\s*(?:karo|kar)?|गूगल\s*पर\s*(?:सर्च|खोजो)?)\s+(.+)", t, flags=re.IGNORECASE)
    if g_match and g_match.group(1).strip(" .?,!"):
        q = g_match.group(1).strip(" .?,!")
        sh("termux-open-url", f"https://www.google.com/search?q={urllib.parse.quote_plus(q)}")
        return f"Google par {q} search kar diya, boss."
    if any(w in low for w in ("youtube", "यूट्यूब")):
        query = extract_youtube_query(t)
        if query:
            open_youtube_search(query)
            return f"YouTube open karke {query} search kar diya, boss."
        sh("termux-open-url", "https://youtube.com")
        return "YouTube khol diya, boss."
    return None

def main():
    global RUNNING
    if not API_KEY: sys.exit("JARVIS_API_KEY missing. Set JARVIS_API_KEY first.")
    if not os.path.exists(CONTACTS_FILE): save_json(CONTACTS_FILE, {"pankaj": "919001632657"})
    threading.Thread(target=watcher_loop, daemon=True).start()
    say("Darinda online a Gaya boss")
    while True:
        print("Listening...")
        heard = listen()
        if not heard: continue
        print(f"YOU: {heard}")
        if any(w in heard.lower() for w in ("bye", "exit", "band karo darinda", "stop darinda", "band karo jarvis", "stop jarvis")):
            RUNNING = False
            say("Bye boss!")
            break
        say(phone_action(heard) or ask_ai(heard))

if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: RUNNING = False; print("\nBye boss!")
