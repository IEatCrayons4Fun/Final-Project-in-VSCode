import html
import gradio as gr

CSS = """
.flagged-red    { background:#f8d7da; color:#222; padding:8px; border-radius:6px; }
.flagged-yellow { background:#fff3cd; color:#222; padding:8px; border-radius:6px; }
.flagged-green  { background:#d4edda; color:#222; padding:8px; border-radius:6px; }
#title-box { border-left: 6px solid #4f46e5; padding-left: 10px; }
"""

KEYWORDS = {"urgent": "red", "maybe": "yellow", "thanks": "green"}


def render_flagged(text):
    """Escape text first, then wrap lines in colored boxes."""
    out = []
    for line in text.splitlines():
        safe = html.escape(line)
        color = "green"
        for word, c in KEYWORDS.items():
            if word in line.lower():
                color = c
                safe = safe.replace(word, f"<b><u>{word}</u></b>")
                break
        out.append(f'<div class="flagged-{color}">{safe}</div>')
    return "".join(out)


def scan(text):
    if not text.strip():
        return gr.update(visible=False), gr.update(visible=False), "Nothing to scan."
    return (
        gr.update(visible=True, value=render_flagged(text)),  # show results
        gr.update(visible=True),  # show clear button
        f"Scanned {len(text.splitlines())} line(s).",
    )


def clear():
    return "", gr.update(visible=False), gr.update(visible=False), ""


with gr.Blocks() as demo:  # Gradio 6: move css=CSS to demo.launch(css=CSS)
    # 2. Layout: Sidebar
    with gr.Sidebar():
        gr.Markdown("## Sidebar\nCould hold uploads and file lists.")
        gr.File(label="Upload", file_count="multiple", height=150)
        gr.Dataframe(
            value=[["a.txt", 3], ["b.txt", 7]],
            headers=["File", "Lines"],
            interactive=False,  # read-only
            max_height=200,
            label="Files",
        )

    # 5. Markdown with elem_id for CSS
    gr.Markdown(
        "# Layout Demo\nHeadings, **bold**, lists, [links](https://gradio.app).",
        elem_id="title-box",
    )

    # 2. Layout: Tabs
    with gr.Tabs():
        with gr.Tab("Scan"):
            # Row + Column with scale
            with gr.Row():
                with gr.Column(scale=2):
                    # 3. Component options
                    messages = gr.Textbox(
                        label="Messages",
                        placeholder="Type a few lines. Try 'urgent', 'maybe', 'thanks'",
                        info="One message per line.",
                        lines=6,
                        max_lines=12,
                    )
                    with gr.Row():
                        scan_btn = gr.Button("Scan", variant="primary")
                        # 4. Hidden until first scan
                        clear_btn = gr.Button(
                            "Clear", variant="stop", size="lg", visible=False
                        )
                with gr.Column(scale=1):  # noqa: SIM117
                    # Group joins components into one box
                    with gr.Group():
                        status = gr.Textbox(label="Status", interactive=False)
                        gr.Textbox(
                            label="Read-only note",
                            value="I can't be edited",
                            interactive=False,
                        )

            # 5. gr.HTML results, hidden until scan finishes
            results = gr.HTML(visible=False)

            # 6. Custom CSS class on a component
            gr.Textbox(
                label="Styled with elem_classes",
                value="Red box via CSS class",
                elem_classes="flagged-red",
                interactive=False,
            )

            # 2. Accordion
            with gr.Accordion("Additional Options", open=False):
                gr.Checkbox(label="Case sensitive")
                gr.Slider(1, 10, value=3, label="Threshold")

        with gr.Tab("About"):
            gr.Markdown("A second tab. Tabs separate sections on one page.")

    scan_btn.click(scan, messages, [results, clear_btn, status])
    clear_btn.click(clear, None, [messages, results, clear_btn, status])

demo.launch(css=CSS)  # Gradio 6: demo.launch(css=CSS)
