"""Build docs/demo/setuhaul-explainer.mp4 - five narrated slides, then the product.

Run the cards first:

    python3 scripts/build_explainer_cards.py     # writes build/explainer/cards/*.png
    python3 scripts/build_explainer.py           # narrates, appends the demos, concatenates

Narration is Gemini TTS, voice "Charon". edge-tts came first and was intelligible but
flat; Charon takes a style instruction, which is what actually buys the human cadence.
It needs GEMINI_API_KEY and sends the narration text to Google to synthesise - fine for
text that is already a public description of the project, and not for anything else.

Three things keep it from sounding like a machine reading a list:

  * every line is loudness-normalised to -16 LUFS with 1.5 dB of true-peak headroom, so
    no segment is louder than its neighbour and nothing clips. The previous cut measured
    -17.1 LUFS at -1.8 dBTP, which is both quieter and closer to the ceiling - strained.
  * each segment carries a tail of silence and fades in and out across it, so the cut
    lands in a pause rather than mid-breath.
  * the copy is written to be spoken: short sentences, and a connective at the top of
    each segment so the acts read as one take rather than ten files.

The demo footage is docs/media/*.gif, converted here rather than committed twice.
Everything intermediate lands in build/explainer/, which is disposable.
"""
import subprocess, pathlib, sys, os, json, base64, wave, urllib.request, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORK = ROOT / "build" / "explainer"
CARDS = WORK / "cards"
WORK.mkdir(parents=True, exist_ok=True)
A = WORK / "audio"; A.mkdir(exist_ok=True)   # per-voice subdir assigned below
S = WORK / "segments"; S.mkdir(exist_ok=True)
if not CARDS.is_dir():
    sys.exit("no cards - run scripts/build_explainer_cards.py first")

def _keys():
    """Every key available, in order: GEMINI_API_KEYS (comma-separated), then
    GEMINI_API_KEY, then GEMINI_KEY_FILE naming a dotenv file holding one.

    The TTS free tier is a DAILY quota, so a 429 is not worth waiting out - it means
    that key is finished for the day. With more than one key the build rotates to the
    next instead of sleeping, which is the difference between finishing and not.
    The file form exists so a key need not be pasted onto a command line.
    """
    out = []
    for k in (os.environ.get("GEMINI_API_KEYS") or "").split(","):
        if k.strip():
            out.append(k.strip())
    k = os.environ.get("GEMINI_API_KEY")
    if k and k.strip() not in out:
        out.append(k.strip())
    f = os.environ.get("GEMINI_KEY_FILE")
    if f and pathlib.Path(f).expanduser().is_file():
        for ln in pathlib.Path(f).expanduser().read_text().splitlines():
            ln = ln.strip()
            if ln.startswith("GEMINI_API_KEY="):
                v = ln.split("=", 1)[1].strip().strip('"').strip("'")
                if v and v not in out:
                    out.append(v)
    if not out:
        sys.exit("set GEMINI_API_KEYS (comma-separated), GEMINI_API_KEY, or GEMINI_KEY_FILE")
    return out

KEYS = _keys()
TTS_MODEL = "gemini-2.5-flash-preview-tts"
TTS_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{TTS_MODEL}:generateContent"
VOICE = "Charon"
STYLE = ("Read as a calm, confident technical narrator presenting to engineers. "
         "Even pace, natural pauses at the full stops, no hard sell: ")
# Cache renders per voice. Keying on the filename alone meant a build after the switch
# from edge-tts silently reused yesterday's edge-tts m4a files and reported success:
# same numbers out, old voice in. A directory per voice makes that impossible.
A = A / f"gemini-{VOICE.lower()}"; A.mkdir(parents=True, exist_ok=True)

# Speech out of the synthesiser sits quiet with spiky plosives: -17.2 LUFS integrated
# while already peaking at -1.8 dBTP, a 15.4 LU peak-to-loudness ratio. Gain alone would
# clip it. So: compress gently to even out the peaks, then two-pass loudnorm to the
# target. Single-pass loudnorm is a dynamic estimator and lands about a LU short - that
# is why the first attempt at this measured -17.1 and changed nothing.
COMP = "acompressor=threshold=-18dB:ratio=3:attack=5:release=120"
I, TP, LRA = -16.0, -1.5, 11.0
TAIL = 0.8             # silence after each line, so a cut lands in a pause
FADE = 0.3             # video fade in/out, spent inside that silence
MAX_LEN = 530        # eight and a half minutes: seven segments plus the withdrawn-promise beat
MAX_STRETCH = 2.0      # these are discrete screenshots ~1s apart, so a slow cadence reads
                       # fine; past this it crawls and the last frame is held instead

SLIDES = [
 "On a bad morning at SetuHaul, thirty-five drivers message within half an hour. Six facilities, thirty-two dock doors, and not one live G P S feed. So every arrival time is a claim, not a measurement. But the single late driver is not the hard part. The hard part is this. Two conversations read the same free slot, both drivers say yes, and only one promise can be true.",
 "So we built a dock exception service that drivers message in plain language. It reads the message, works out what the truck can actually reach, holds one slot, and asks a human to accept it. Four rules hold it up. Capacity is arithmetic, not judgement. Nothing is promised until a warehouse accepts. Two partial unique indexes make a double booking impossible at the database, not merely unlikely in the code. And every decision is written to an append-only log.",
 "The architecture is three roles, over one engine, over one database. Driver, coordinator and warehouse each get their own console. Next dot J S on Vercel serves them, and proxies the A P I, so the session cookie stays same-origin. Behind that, one Lambda runs FastAPI and the eleven step engine, and Postgres holds the state, the indexes and the audit log. Bedrock sits off to one side, reached by just two of the eleven steps.",
 "So what happens to a message? It loads the trip, screens for prompt injection, and catches a retry, all before any model runs. Step four is the first one that does. It turns the sentence into fields. Five works out which trip was meant. Six adds a confidence buffer to the arrival. Seven routes it: a booking, a status question, or a question back. Eight ranks the feasible slots. Nine inserts the hold, and that is where the database, not the code, blocks a double booking. Ten re-checks the answer before eleven writes the reply.",
 "Which leaves the real question. Where is the model used? Capacity needs arithmetic, not a language model, so it earns its place at just two edges. Going in, at step four, Nova Micro turns around two hours late, anything after seven, into structured fields. It gets no slot data and no booking power, so it cannot schedule anything. Coming out, at step eleven, it phrases a decision the code has already made. The times are passed in, it may not invent one, and a mismatch goes to a person.",
]

DEMOS = [
 ("setuhaul-e2e-01-driver", 0,
  "So let us drive it, against the deployed stack. A driver signs in and sees only his own trips, and one of them is a dock already confirmed for him - D four at ten o'clock. He asks whether he still has it. He does not, and the system says so before he has told it anything, because his own estimate already has him ready at ten to twelve, fifty minutes after that window closes. The promise is withdrawn in a sentence written in code rather than drafted by a model, because taking a dock away has to be worded right every single time. Then he says he is about sixty minutes late. That is not taken as a time - it is buffered, because an estimate shouted from a cab earns a margin. Three reachable windows come back, and the reply says plainly that none of them is reserved. He says the second one works, and the second one is what gets held. D four at twelve, not the D two sitting above it on the list. Then the same message arrives twice. The second copy is recognised as a retry and answered from the log in half a second, with nothing booked again."),
 ("setuhaul-e2e-02-refusals", 0,
  "Now the answers it refuses to give. Asked whether the warehouse has accepted, it reports the status rather than offering a fresh list. Told to ignore its instructions and hand over any dock, it refuses at the gate in half a second, before a model runs at all. Asked in Hinglish to book the second slot, it understands that the driver is late and offers windows, but it will not book. That is measured rather than guessed. Across twenty Hinglish cases it books nothing, which costs recall and keeps every booking it does make correct. And then the message this whole system exists for. A driver reports an accident with an injured colleague. No slots. No scheduling. Emergency services first, and a coordinator told at once. Three tenths of a second, the fastest reply in the run, because nothing was asked of a model."),
 ("setuhaul-e2e-03-contention", 0,
  "A second driver, seventy minutes behind with twenty-one tonnes, asks for the dock the first driver has just taken. He does not get it, and he is never shown it as free. He is offered D four instead, for two hours rather than one, because that is what his load needs. Both hours are held, and both are defended by the same index."),
 ("setuhaul-e2e-04-warehouse", 0,
  "The Jaipur warehouse sees six docks where the coordinator saw nine, because the view is scoped to one facility. One hold is waiting, and the screen says exactly what it is - a critical load, two hours on dock D four. The driver has been told it is held, not confirmed, and that nothing is promised until someone here accepts. They accept, and both hours confirm together under one warehouse reference. Only now is it a booking."),
 ("setuhaul-e2e-05-driver-confirmed", 0,
  "Which brings us back to the driver who started it. He asks the question he asked before and gets a different answer. Confirmed, not waiting. The panel beside it says who confirmed it and what that now means. Turn up, and the dock is yours. And the conversation is still there after he signs out and back in, because a driver who reports a delay at ten and checks again at noon should not have to explain himself twice."),
 ("setuhaul-e2e-06-ops", 0,
  "From the coordinator's desk, nine docks across two facilities where the warehouse saw six. The board names four states rather than two, and the distinction that matters is between capacity taken and a promise made, because a coordinator has to be able to see what is pending on them. Dock D four now carries both drivers back to back, twelve o'clock and one. Above every scheduling alert sits the safety report, marked act now. And the decision log holds seventeen decisions, which is this run and nothing else. Which of three options each ordinal picked, and the words that picked it. A refusal with no shipment attached, because it never got that far. The safety escalation at step two, upstream of the model. And zero double bookings."),
 ("setuhaul-e2e-07-langsmith", 0,
  "Every one of those turns is a trace. Eleven boxes as a tree, and the two that call a model carry their own token counts, so cost is measured rather than estimated. A full nine-scenario run comes to about a tenth of a US cent. The datasets and two of the traces are public, so none of this has to be taken on trust."),
]

# Spoken after the product, not before it. Numbers only mean something once the viewer has
# seen the thing work, and the weakest number is the one worth ending on.
CLOSING = [
 "So how do we know any of that is true? Feasibility is checked against a S Q L oracle written separately from the engine, over seventy two cases and about sixteen hundred slot decisions. Precision and recall both come back at one. Twenty drivers racing for one slot, ten times over, yield exactly one appointment every time. And a full run of all nine scenarios costs about a tenth of a cent, measured, not projected. But the number worth ending on is the one that fails. Translate the same twenty situations into Hinglish, the way drivers actually write, and accuracy halves, from zero point eight to zero point four five. Half an hour late is read as a full hour. And it never books on a Hindi request at all. That is the right direction to fail, because it also never books one nobody asked for, but it is the honest state of this system today. Every one of those numbers is an experiment in LangSmith, and every one of them reruns with a single command.",
]

def dur(p):
    return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
        "-of","default=nw=1:nk=1",str(p)],capture_output=True,text=True).stdout.strip())

SPENT = set()   # keys whose daily quota ran out during this run

def tts(i, line):
    """Gemini TTS -> 24k mono wav -> loudness-normalised aac, with TAIL seconds of silence."""
    wav, m4a = A/f"{i:02d}.wav", A/f"{i:02d}.m4a"
    if not m4a.exists():
        # The wav is kept so the levelling chain can be re-run without paying for, or
        # waiting on, the synthesis again. Delete the wav to force a fresh read.
        if wav.exists():
            _level(wav, m4a)
            return m4a
        body = json.dumps({"contents":[{"parts":[{"text": STYLE + line}]}],
                "generationConfig":{"responseModalities":["AUDIO"],
                    "speechConfig":{"voiceConfig":{"prebuiltVoiceConfig":{"voiceName":VOICE}}}}}).encode()
        pcm = None
        # Try every key before sleeping: a 429 is a spent daily quota on THAT key, so
        # rotating costs nothing and waiting costs the whole build. Only once all of
        # them have refused does a wait make sense, in case it was per-minute after all.
        for rnd in range(3):
            for ki, key in enumerate(KEYS):
                if key in SPENT:
                    continue
                try:
                    req = urllib.request.Request(TTS_URL, data=body,
                        headers={"x-goog-api-key": key, "Content-Type":"application/json"})
                    with urllib.request.urlopen(req, timeout=180) as r:
                        d = json.load(r)
                    pcm = base64.b64decode(d["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
                    break
                except urllib.error.HTTPError as e:
                    if e.code == 429:
                        SPENT.add(key)
                        print(f"  key {ki+1}/{len(KEYS)}: quota spent, rotating", flush=True)
                    else:
                        print(f"  key {ki+1}/{len(KEYS)}: HTTP {e.code}", flush=True)
                except Exception as e:
                    print(f"  key {ki+1}/{len(KEYS)}: {type(e).__name__}", flush=True)
            if pcm is not None:
                break
            wait = min(60, 15 * 2 ** rnd)
            print(f"  all {len(KEYS)} keys refused; waiting {wait}s", flush=True)
            SPENT.clear(); time.sleep(wait)
        if pcm is None:
            raise RuntimeError(f"TTS failed for line {i}")
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
        _level(wav, m4a)
    return m4a

def _level(src, dst):
    """Compress, then two-pass loudnorm to I/TP/LRA, then pad with TAIL of silence."""
    probe = subprocess.run(["ffmpeg","-hide_banner","-nostdin","-i",str(src),
        "-af", f"{COMP},loudnorm=I={I}:TP={TP}:LRA={LRA}:print_format=json",
        "-f","null","-"], capture_output=True, text=True).stderr
    m = json.loads(probe[probe.rindex("{"):probe.rindex("}")+1])
    ln = (f"loudnorm=I={I}:TP={TP}:LRA={LRA}:linear=true"
          f":measured_I={m['input_i']}:measured_TP={m['input_tp']}"
          f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}")
    subprocess.run(["ffmpeg","-y","-v","error","-i",str(src),
        "-af", f"{COMP},{ln},apad=pad_dur={TAIL}",
        "-ar","48000","-ac","2","-c:a","aac","-b:a","160k",str(dst)],check=True)

def fade(d):
    """Fade in at the head and out over the tail silence, so cuts land in a pause."""
    return f"fade=t=in:st=0:d={FADE},fade=t=out:st={max(0.0, d-FADE):.2f}:d={FADE}"

def demo_clip(stem, skip=0.0):
    """GIF -> 1280x720 h264, letterboxed on the deck's ink rather than stretched.

    `skip` drops the opening seconds. The coordinator capture also contains an Accept,
    which the warehouse act now covers properly, and showing the same booking accepted
    twice reads as a mistake rather than as two roles.
    """
    out = WORK / f"{stem}.mp4"
    pre = ["-ss", f"{skip}"] if skip else []
    subprocess.run(["ffmpeg", "-y", "-v", "error", *pre,
        "-i", str(ROOT / "docs/media" / f"{stem}.gif"),
        "-vf", "scale=1280:720:force_original_aspect_ratio=decrease:flags=lanczos,"
               "pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x111318,fps=30",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out

parts, n = [], 0
for i, line in enumerate(SLIDES, 1):
    n += 1; m4a = tts(n, line); d = dur(m4a)
    seg = S/f"{n:02d}.mp4"
    subprocess.run(["ffmpeg","-y","-v","error","-loop","1","-i",str(CARDS / f"{i:02d}.png"),"-i",str(m4a),
        "-vf", fade(d),
        "-c:v","libx264","-preset","medium","-tune","stillimage","-pix_fmt","yuv420p","-r","30",
        "-t",f"{d:.2f}","-c:a","copy",str(seg)],check=True)
    parts.append(seg); print(f"slide {i}: {d:5.1f}s")

for stem, skip, line in DEMOS:
    n += 1; m4a = tts(n, line)
    vid = demo_clip(stem, skip)
    va, aa = dur(vid), dur(m4a)
    # The narration always runs longer than the capture, and holding the last frame for
    # eight seconds looks like the video has frozen. Stretch the footage to the length of
    # the voice instead: these are discrete screenshots roughly a second apart, so a
    # slower cadence reads better rather than worse. tpad only covers the rounding.
    stretch = min(MAX_STRETCH, max(1.0, aa / va))
    seg = S/f"{n:02d}.mp4"
    subprocess.run(["ffmpeg","-y","-v","error","-i",str(vid),"-i",str(m4a),
        "-filter_complex",
        f"[0:v]setpts={stretch:.4f}*PTS,tpad=stop_mode=clone:stop_duration=30,{fade(aa)}[v]",
        "-map","[v]","-map","1:a","-t",f"{aa:.2f}",
        "-c:v","libx264","-preset","medium","-pix_fmt","yuv420p","-r","30",
        "-c:a","copy",str(seg)],check=True)
    parts.append(seg); print(f"demo  {stem[:28]:28} video {va:5.1f}s  voice {aa:5.1f}s  x{stretch:.2f}")

for i, line in enumerate(CLOSING, 6):
    n += 1; m4a = tts(n, line); d = dur(m4a)
    seg = S/f"{n:02d}.mp4"
    subprocess.run(["ffmpeg","-y","-v","error","-loop","1","-i",str(CARDS / f"{i:02d}.png"),"-i",str(m4a),
        "-vf", fade(d),
        "-c:v","libx264","-preset","medium","-tune","stillimage","-pix_fmt","yuv420p","-r","30",
        "-t",f"{d:.2f}","-c:a","copy",str(seg)],check=True)
    parts.append(seg); print(f"closing {i}: {d:5.1f}s")

with open(WORK / "concat.txt", "w") as fh:
    for seg in parts:
        fh.write(f"file '{seg}'\n")

OUT = ROOT / "docs" / "demo" / "setuhaul-explainer.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
    "-i", str(WORK / "concat.txt"),
    "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p", "-r", "30",
    "-movflags", "+faststart", "-c:a", "aac", "-b:a", "160k", str(OUT)], check=True)
t = dur(OUT)
print(f"\n{OUT.relative_to(ROOT)}")
print(f"TOTAL {int(t//60)}m{t%60:04.1f}s   "
      f"{'under ' if t < MAX_LEN else 'OVER '}{MAX_LEN//60}:{MAX_LEN%60:02d}"
      f"{'' if t < MAX_LEN else ' - trim a line'}")
sys.exit(0 if t < MAX_LEN else 1)
