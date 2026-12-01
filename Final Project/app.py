import csv
import html
import json
import os
import re
import shutil
import sys

import gradio as gr
import requests

# ---------- Settings ----------
APP_DIR = os.path.dirname(os.path.abspath(__file__))
IS_COLAB = "google.colab" in sys.modules
DATA_DIR = "/content" if IS_COLAB else APP_DIR

LOG_DIR = os.path.join(DATA_DIR, "chat_logs")
KEYWORD_FILE = os.path.join(DATA_DIR, "keywords.json")
SEED_FILE = os.path.join(APP_DIR, "bad_words.txt")
DEFAULT_URL = "https://raw.githubusercontent.com/fpunavarro/cop1009_final_project_chat_logs/f103a66b561dbb087273f9f186d206b0277a0d0d/face_magazine_posts.csv"
DEFAULT_WORDS = [
    "hurt",
    "pathetic",
    "terrible",
    "miserable",
    "upset",
    "attacking",
    "insulting",
    "personal",
    "look down on",
]
EXTENSIONS = (".txt", ".json", ".csv")
EMOJI = {"green": "🟢", "yellow": "🟡", "red": "🔴"}
HEX = {"green": "#16a34a", "yellow": "#ca8a04", "red": "#dc2626"}

os.makedirs(LOG_DIR, exist_ok=True)


# Loading and Saving Keywords
def load_keywords():
    """Returns {keyword: initial_score}. Keywords are always lowercase."""
    words = None
    if os.path.isfile(KEYWORD_FILE):
        try:
            with open(KEYWORD_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                words = {str(k): data[k] for k in data}
            elif isinstance(data, list):  # older list-only format
                words = {str(w): 1 for w in data}
        except (OSError, ValueError):
            words = None
    elif os.path.isfile(SEED_FILE):
        try:
            with open(SEED_FILE, "r", encoding="utf-8-sig") as f:
                words = {w: 1 for w in f.read().split(",")}
        except OSError:
            words = None
    if words is None:
        words = {w: 1 for w in DEFAULT_WORDS}

    cleaned = {}
    for word, score in words.items():
        word = word.strip().lower()
        try:
            score = max(1, int(score))
        except (TypeError, ValueError):
            score = 1
        if word:
            cleaned[word] = score
    return cleaned


def save_keywords(keywords):
    try:
        with open(KEYWORD_FILE, "w", encoding="utf-8") as f:
            json.dump(keywords, f, indent=2)
    except OSError as exc:
        gr.Warning(f"Could not save keywords: {exc}")


def keyword_rows():
    kw = load_keywords()
    return [[w, kw[w]] for w in sorted(kw)]


# Reading chat logs
def read_field(row, names):
    lowered = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for name in names:
        if lowered.get(name) is not None:
            return str(lowered[name]).strip()
    return ""


def entry_from_row(row):
    date = read_field(row, ["date"])
    time = read_field(row, ["time"])
    return {
        "time": (date + " " + time).strip(),
        "user": read_field(row, ["user", "user_name", "username", "name"]),
        "message": read_field(row, ["message", "post", "text", "content"]),
    }


def parse_txt(path):
    entries = []
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not (line.startswith("[") and "]" in line):
                continue
            end = line.index("]")
            user, _, message = line[end + 1 :].strip().partition(":")
            entries.append(
                {
                    "time": line[1:end].strip(),
                    "user": user.strip(),
                    "message": message.strip(),
                }
            )
    return entries


def parse_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("expected a list of messages")  # noqa: TRY004
    return [entry_from_row(row) for row in data if isinstance(row, dict)]


def parse_csv(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return [entry_from_row(row) for row in csv.DictReader(f)]


PARSERS = {".txt": parse_txt, ".json": parse_json, ".csv": parse_csv}


def read_log(path):
    """Returns a list of {"time","user","message"}; raises ValueError on problems."""
    if not os.path.isfile(path):
        raise ValueError(f"file '{path}' was not found")
    ext = os.path.splitext(path)[1].lower()
    if ext not in PARSERS:
        raise ValueError(f"unsupported file type '{ext}' (use .txt, .json, or .csv)")
    try:
        entries = PARSERS[ext](path)
    except (OSError, ValueError, csv.Error) as exc:
        raise ValueError(f"could not read '{os.path.basename(path)}': {exc}")
    entries = [e for e in entries if e["message"]]
    if not entries:
        raise ValueError(f"no messages were found in '{os.path.basename(path)}'")
    return entries


def write_log(path, messages):
    ext = os.path.splitext(path)[1].lower()
    with open(path, "w", encoding="utf-8", newline="") as f:
        if ext == ".csv":
            writer = csv.writer(f)
            writer.writerow(["Time", "User", "Message"])
            for m in messages:
                writer.writerow([m["time"], m["user"], m["message"]])
        elif ext == ".json":
            json.dump(
                [
                    {"Time": m["time"], "User": m["user"], "Message": m["message"]}
                    for m in messages
                ],
                f,
                indent=2,
            )
        else:
            f.write("Time User Message\n")
            for m in messages:
                f.write(f"[{m['time']}] {m['user']}: {m['message']}\n")


# Saved logs
def saved_logs():
    try:
        names = [n for n in os.listdir(LOG_DIR) if n.lower().endswith(EXTENSIONS)]
    except OSError:
        names = []
    return sorted(names)


def log_path(name):
    # basename() keeps a dropdown value from pointing outside the folder
    return os.path.join(LOG_DIR, os.path.basename(name or ""))


def dropdowns(view=None, scan=None, clean=None):
    """Updates for [view_dropdown, log_dropdown, log_remove, clean_dropdown]."""
    names = saved_logs()
    keep = lambda v: v if v in names else None
    return (
        gr.update(choices=names, value=keep(view)),
        gr.update(choices=names, value=keep(scan)),
        gr.update(choices=names, value=None),
        gr.update(choices=names, value=keep(clean)),
    )


# Risk scoring
DIRECTED = re.compile(r"\b(?:you|your|you're|youre|ur|u)\b", re.IGNORECASE)


def build_pattern(keywords):
    if not keywords:
        return None
    words = sorted(keywords, key=len, reverse=True)
    return re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(w) for w in words) + r")(?!\w)",
        re.IGNORECASE,
    )


def score_sentence(sentence, pattern, keywords):
    matches = list(pattern.finditer(sentence))
    if not matches:
        return 0, set()
    found = {m.group().lower() for m in matches}
    score = sum(keywords.get(w, 1) for w in found)
    if len(found) > 1:
        score += 2
    if any(re.match(r"\s*!", sentence[m.end() :]) for m in matches):
        score += 2
    if any(m.group().isupper() for m in matches):
        score += 1
    if DIRECTED.search(sentence):
        score += 2
    return score, found

    # each different keyword's initial score
    # rule 1: keywords together
    # rule 2: keyword followed by !
    # rule 3: ALL CAPS keyword
    # rule 4: aimed at "you" / "your"


def score_message(text, pattern, keywords):
    total, found = 0, set()
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        s, f = score_sentence(sentence, pattern, keywords)
        total += s
        found |= f
    return total, found


# Risk scoring for keywords
def risk_level(score):
    if score <= 3:
        return "green"
    if score <= 6:
        return "yellow"
    return "red"


# ---------- Gradio handlers ----------
def save_upload(filepath):
    if not filepath:
        return dropdowns()
    try:
        read_log(filepath)  # make sure it is a readable chat log first
    except ValueError as exc:
        gr.Warning(f"Upload failed: {exc}")
        return dropdowns()
    name = os.path.basename(filepath)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    try:
        shutil.copyfile(filepath, os.path.join(LOG_DIR, name))
    except OSError as exc:
        gr.Warning(f"Could not save {name}: {exc}")
        return dropdowns()
    gr.Info(f"Saved {name}.")
    return dropdowns(view=name, scan=name, clean=name)


def fetch_default():
    try:
        response = requests.get(DEFAULT_URL, timeout=15)
        response.raise_for_status()
    except requests.RequestException as exc:
        gr.Warning(f"Could not fetch the default log: {exc}")
        return dropdowns()
    response.encoding = "utf-8"
    name = "face_magazine_posts.csv"
    try:
        with open(os.path.join(LOG_DIR, name), "w", encoding="utf-8", newline="") as f:
            f.write(response.text)
    except OSError as exc:
        gr.Warning(f"Could not save {name}: {exc}")
        return dropdowns()
    gr.Info(f"Saved {name}.")
    return dropdowns(view=name, scan=name, clean=name)


def remove_file(name, view, scan, clean):
    if not name:
        gr.Warning("Pick a file to remove first.")
        return dropdowns(view, scan, clean)
    try:
        os.remove(log_path(name))
        gr.Info(f"Removed {name}.")
    except OSError as exc:
        gr.Warning(f"Could not remove {name}: {exc}")
    return dropdowns(view, scan, clean)


def refresh_dropdown():
    return dropdowns()


def show_raw_messages(name):
    if not name:
        return "Pick a chat log first."
    try:
        entries = read_log(log_path(name))
    except ValueError as exc:
        return f"Error: {exc}"
    lines = [f"{e['user']} at {e['time']}: {e['message']}" for e in entries]
    return (
        f"BEGIN LOG ({name}) - {len(entries)} messages\n\n"
        + "\n".join(lines)
        + "\n\nEND LOG"
    )


def clear_messages():
    return gr.update(value=None), ""


def ui_add(word, score):
    kw = load_keywords()
    word = (word or "").strip().lower()
    if not word:
        gr.Warning("Type a keyword first.")
    else:
        try:
            score = max(1, int(score))
        except (TypeError, ValueError):
            score = 1
        kw[word] = score
        save_keywords(kw)
    return (gr.update(value=keyword_rows()), gr.update(choices=sorted(kw), value=None))


def ui_remove(word):
    kw = load_keywords()
    if word in kw:
        del kw[word]
        save_keywords(kw)
    else:
        gr.Warning("Pick a keyword to remove first.")
    return (gr.update(value=keyword_rows()), gr.update(choices=sorted(kw), value=None))


def note(text):
    return f'<div style="padding:8px;">{html.escape(text)}</div>'


def finding_keywords(name):
    if not name:
        return note("Pick a chat log first.")
    try:
        entries = read_log(log_path(name))
    except ValueError as exc:
        return note(f"Error: {exc}")
    keywords = load_keywords()
    pattern = build_pattern(keywords)
    if pattern is None:
        return note("The keyword list is empty. Add keywords first.")

    def mark_safe(text):
        parts, last = [], 0
        for m in pattern.finditer(text):
            parts.append(html.escape(text[last : m.start()]))
            parts.append(f"<b><u>{html.escape(m.group())}</u></b>")
            last = m.end()
        parts.append(html.escape(text[last:]))
        return "".join(parts)

    flagged, rows = [], []
    risk_counts = {"green": 0, "yellow": 0, "red": 0}
    for e in entries:
        score, _ = score_message(e["message"], pattern, keywords)
        if score > 0:
            flagged.append({**e, "score": score})
            level = risk_level(score)
            risk_counts[level] += 1
            rows.append(
                f'<div style="color:{HEX[level]}; margin:4px 0;">'
                f"{EMOJI[level]} [{score}] {html.escape(e['user'])} at "
                f"{html.escape(e['time'])}: {mark_safe(e['message'])}</div>"
            )
    if not flagged:
        rows.append("<div>No flagged lines found.</div>")

    total, count = len(entries), len(flagged)

    cards = [
        ("Total messages", total, "#DFDFDF"),
        ("Flagged", count, "#7f1d1d"),
        ("Green risk", risk_counts["green"], HEX["green"]),
        ("Yellow risk", risk_counts["yellow"], HEX["yellow"]),
        ("Red risk", risk_counts["red"], HEX["red"]),
    ]
    summary = [
        '<section style="margin-top:16px;">'
        '<h3 style="margin:0 0 10px;">Scan summary</h3>'
        '<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(125px, 1fr)); gap:10px;">'
        + "".join(
            '<div style="padding:12px; border:1px solid #cbd5e1; border-radius:10px; '
            'background:var(--block-background-fill, #f8fafc);">'
            f'<div style="font-size:12px; color:#64748b;">{label}</div>'
            f'<div style="font-size:22px; font-weight:700; color:{color};">{value}</div>'
            "</div>"
            for label, value, color in cards
        )
        + '</div><h3 style="margin:16px 0 8px;">Top 3 riskiest messages</h3><ol>'
    ]
    top = sorted(flagged, key=lambda f: -f["score"])[:3]
    if top:
        for f in top:
            color = HEX[risk_level(f["score"])]
            summary.append(
                f'<li style="color:{color}; margin:6px 0;">[{f["score"]}] '
                f"{html.escape(f['user'])} at {html.escape(f['time'])}: "
                f"{html.escape(f['message'])}</li>"
            )
    else:
        summary.append("<li>None</li>")
    summary.append("</ol></section>")

    return (
        f'<div style="max-height:500px; overflow:auto; padding:8px;">'
        f"<b>SCAN: {html.escape(name)}</b>"
        + "".join(rows)
        + "".join(summary)
        + "</div>"
    )


def clean_log(name, overwrite, view, scan):
    if not name:
        return ("Pick a chat log first.",) + dropdowns(view, scan, None)
    keywords = load_keywords()
    pattern = build_pattern(keywords)
    if pattern is None:
        return ("The keyword list is empty. Add keywords first.",) + dropdowns(
            view, scan, name
        )
    path = log_path(name)
    try:
        entries = read_log(path)
        cleaned = [
            {**e, "message": pattern.sub("[redacted]", e["message"])} for e in entries
        ]
        changed = sum(
            1 for a, b in zip(entries, cleaned) if a["message"] != b["message"]
        )
        base, ext = os.path.splitext(path)
        out = path if overwrite else f"{base}_cleaned{ext}"
        write_log(out, cleaned)
    except (ValueError, OSError) as exc:
        return (f"Error: {exc}",) + dropdowns(view, scan, name)
    msg = (
        f"Cleaned {name} in place ({changed} lines changed)."
        if overwrite
        else f"Saved a cleaned copy as {os.path.basename(out)} ({changed} lines changed)."
    )
    return (msg,) + dropdowns(view, scan, name)


# ---------- Main UI ----------
with gr.Blocks(title="Chat Sentinel") as demo:
    gr.Markdown("# Chat Sentinel")

    # File Uploading UI
    with gr.Row():
        with gr.Column():
            upload_box = gr.File(
                label="Upload a chat log (.txt, .json, .csv)",
                type="filepath",
                file_types=[".txt", ".json", ".csv"],
                height=150,
            )
            default_btn = gr.Button(
                "Download default chat log from URL", variant="secondary"
            )
        with gr.Column():
            log_remove = gr.Dropdown(
                choices=saved_logs(), label="File to remove", scale=2
            )
            log_remove_btn = gr.Button("Remove file", variant="primary", scale=2)

    # Looking at the Messages
    with gr.Row():
        with gr.Column():
            messages_box = gr.Textbox(
                label="Messages",
                max_lines=10,
                interactive=False,
                placeholder="Loaded Chat Logs will appear here",
            )

            clear_button = gr.Button("Clear Viewed Chat Log", variant="primary")

        with gr.Column():
            view_dropdown = gr.Dropdown(
                choices=saved_logs(), label="Viewing chat logs (pick one)"
            )
            view_chatlogs = gr.Button("View Chat Logs", variant="primary")

    # Different Tabs
    with gr.Accordion("Additional Options", open=False):
        with gr.Tab("Keywords"):  # noqa: SIM117
            with gr.Row():
                with gr.Column():
                    keyword_table = gr.Dataframe(
                        value=keyword_rows(),
                        headers=["Keyword", "Initial score"],
                        interactive=False,
                        label="Current keywords",
                    )
                with gr.Column():
                    new_word = gr.Textbox(
                        label="New keyword or phrase / Update keyword",
                        placeholder="Type in a keyword",
                    )
                    new_score = gr.Number(
                        label="Initial score (1 - 3 - 7)",
                        value=0,
                        precision=0,
                        minimum=0,
                    )
                    add_button = gr.Button("Add / Update keyword", variant="primary")
                    remove_dropdown = gr.Dropdown(
                        choices=sorted(load_keywords()), label="Keyword to remove"
                    )
                    remove_button = gr.Button("Remove keyword", variant="primary")

        with gr.Tab("Scan"):
            gr.Markdown("### Scan a chat log for keywords")
            log_dropdown = gr.Dropdown(
                choices=saved_logs(), label="Scanning Chat Log (pick one)"
            )
            scan_button = gr.Button("Scan for keywords", variant="primary")
            scan_output = gr.HTML(
                label="Scan results",
                interactive=False,
                placeholder="Scan results will appear here",
            )

        with gr.Tab("Clean"):
            gr.Markdown("### Redact keywords from a chat log")
            clean_dropdown = gr.Dropdown(
                choices=saved_logs(), label="Chat log to clean (pick one)"
            )
            with gr.Row():
                clean_copy_btn = gr.Button(
                    "Clean / Save cleaned copy", variant="primary"
                )
                clean_main_btn = gr.Button(
                    "Clean main copy (overwrites main log)", variant="stop"
                )
            clean_output = gr.Textbox(
                label="Clean results",
                interactive=False,
                placeholder="Clean results will appear here",
            )

    #  UI Function
    all_dropdowns = [view_dropdown, log_dropdown, log_remove, clean_dropdown]

    upload_box.upload(save_upload, upload_box, all_dropdowns)
    default_btn.click(fetch_default, None, all_dropdowns)
    log_remove_btn.click(
        remove_file,
        [log_remove, view_dropdown, log_dropdown, clean_dropdown],
        all_dropdowns,
    )
    demo.load(refresh_dropdown, None, all_dropdowns)

    view_chatlogs.click(show_raw_messages, view_dropdown, messages_box)
    clear_button.click(clear_messages, None, [view_dropdown, messages_box])

    add_button.click(ui_add, [new_word, new_score], [keyword_table, remove_dropdown])
    remove_button.click(ui_remove, remove_dropdown, [keyword_table, remove_dropdown])

    scan_button.click(finding_keywords, [log_dropdown], [scan_output])

    clean_copy_btn.click(
        lambda n, v, s: clean_log(n, False, v, s),
        [clean_dropdown, view_dropdown, log_dropdown],
        [clean_output] + all_dropdowns,
    )
    clean_main_btn.click(
        lambda n, v, s: clean_log(n, True, v, s),
        [clean_dropdown, view_dropdown, log_dropdown],
        [clean_output] + all_dropdowns,
    )

try:
    theme = gr.Theme.from_hub("CultriX/gradio-theme")
except Exception:  # noqa: BLE001
    theme = gr.Theme.Soft()
demo.launch(theme=theme, share=IS_COLAB)
