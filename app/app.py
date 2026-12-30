"""Match event search: ask a question about Leverkusen's 2023/24 season and see the moments on the pitch.

Run from the repository root:
    python -m streamlit run app/app.py
"""
import json

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from match_event_search.graph import season_graph
from match_event_search.llm_parser import LLMParser
from match_event_search import describe
from match_event_search.plotting import PlotColours, moment_events, plot_moment, plot_overview, plot_routes
from match_event_search.similarity import summary as summary_line
from match_event_search.query import QueryError, search
from match_event_search.rule_parser import ParseError, Vocabulary, parse_verbose
from match_event_search.theme import theme_picker, use_theme

EXAMPLES = [
    "Progressive passes by the left back after the 60th minute",
    "Turnovers in our own half that led to a shot within 10 seconds",
    "Regains in the final third that led to a goal",
    "Wirtz's dribbles in the box",
    "Crosses from the right followed by a headed shot",
    "Shots conceded from corners",
    "Goalkeeper passes to a defender intercepted that led to conceding a goal",
]
MAX_ROWS = 1000
PARSERS = ["Rule-based (v1)", "LLM (v2)"]

GUIDE = """
**Build the question in this order:** *[who] [action] [where / when]*, then **that led to**, then *[next action]*
*[within N seconds]*. Steps are split at "led to", "followed by", "resulting in" and "then".

| You want | Write |
|---|---|
| Players | surname or full name: Wirtz, Grimaldo, Hincapié |
| Roles | goalkeeper, defenders, centre backs, left / right back (wing backs included), full backs, defensive midfielders, midfielders, wingers, striker |
| Receiver | passes **to** a defender, **to** the left back, **to** Boniface |
| Actions | passes, carries, dribbles, shots, goals, crosses, through balls, switches, cutbacks, key passes, assists, headers, tackles, interceptions, clearances, blocks, aerials, fouls, pressing |
| Derived | progressive, turnovers / lost the ball / intercepted (a pass), regains / won the ball, box entries / into the box |
| Outcome | successful, completed, failed, incomplete; shots on target / off target / blocked |
| Where | own half, opponent half, final / middle / defensive third, in the box, our own box, their box, left wing, left half-space, from the left |
| When | after the 60th minute, before the 30th minute, between the 30th and 45th minute, last 15 minutes, first / second half |
| Situation | under pressure, not under pressure, counter attacks, transitions, build-up, set pieces, high press, low block, counterpressing, when winning / drawing / losing |
| Set pieces | corners, free kicks, throw-ins, goal kicks, penalties; **from corners** = anything after a corner |
| Opponent | goals conceded, shots conceded, their shots, against Bayern, at home, away |

**Good to know**
- No team mentioned means Leverkusen; say *their*, *opponent* or *conceded* for the other team.
- A turnover is placed where the losing action started (a pass played from our box is a turnover in our box);
  for where the opponent won the ball, ask for *opponent regains in our box*.
- "Led to" stops when the ball goes dead (throw-in, free kick, corner, goal kick, kick-off, keeper restart).
- Give sequences a time limit ("within 20 seconds"). Without one, the next step must be in the same possession,
  or within 15 s when the ball changes team (30 s when it is a goal).
- Small typos in football words are corrected (shown above the results); names must be spelt right.
- Not supported yet: "or" between different things, negation (apart from "not under pressure"), score lines.
- Check **Query** to see how the question was read. If it cannot be phrased, write the query in the JSON tab.
"""

st.set_page_config(page_title="Match event search", page_icon=":soccer:", layout="wide")
theme = use_theme()
colours = PlotColours(ours=theme.mark, theirs=theme.second, pitch=theme.panel, lines=theme.neutral, text=theme.ink,
                      ring="#2fc48d" if theme.dark else "#1D9E75")
st.html(f"""<style>
/* Below the toolbar, which is 3.75rem high and takes the clicks above that */
.block-container {{ max-width: 1440px; padding-top: 3.9rem; }}
[data-testid="stHeader"] {{ background: transparent; }}
.st-key-top_bar h1 {{ font-size: 1.9rem; font-weight: 700; letter-spacing: -0.02em; padding: 0; }}
.st-key-top_bar [data-testid="stMarkdownContainer"] {{ margin-bottom: 0; }}
div[class*="st-key-card_"] {{ background: {theme.panel}; border: 1px solid {theme.line};
                              border-radius: 0.7rem; padding: 1rem 1.2rem; }}
div[class*="st-key-card_"] h3 {{ font-size: 1.25rem; padding-top: 0; }}
div[class*="st-key-card_"] [data-baseweb="input"], div[class*="st-key-card_"] [data-testid="stTextInputRootElement"],
div[class*="st-key-card_"] [data-testid="stTextAreaRootElement"] {{ background: {theme.page}; }}
div[class*="st-key-card_"] [data-testid="stExpander"] details {{ background: {theme.page}; }}
</style>""")


@st.cache_resource(show_spinner="Tagging the season and building the graph...")
def load():
    g = season_graph()
    return g, Vocabulary.from_tags(g.graph["tags"]), LLMParser(g)


@st.cache_resource
def llm_answers() -> dict:
    """Questions the LLM parser has answered, so asking again costs nothing.

    Only the model's own answers are kept: a fallback (e.g. no API key yet)
    is asked again next time.
    """
    return {}


def read_question(question: str, parser: str):
    """The query for a question, plus what to tell the user about how it was read."""
    if parser == PARSERS[0]:
        parsed = parse_verbose(question, vocab)
        return parsed.query, parsed.unparsed, parsed.corrected, None
    answers = llm_answers()
    if question not in answers:
        with st.spinner("Asking the model..."):
            result = llm.parse(question)
        if result.parser == "llm":
            answers[question] = result
    else:
        result = answers[question]
    if result.query is None:
        raise ParseError(result.note)
    return result.query, result.unparsed, result.corrected, result


def use_example():
    """Copy the clicked example into the question box (runs before the box is drawn)."""
    if st.session_state.example:
        st.session_state.question = st.session_state.example
        st.session_state.example = None  # so the same example can be picked again later


def time_label(row) -> str:
    return f"{int(row.minute)}:{int(row.second):02d}"


g, vocab, llm = load()
tags = g.graph["tags"]

with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute", key="top_bar"):
    st.title("Match event search", anchor=False)
    theme_picker(theme)
st.caption("Bayer Leverkusen, Bundesliga 2023/24, 34 matches. Data: StatsBomb open data.")

if "question" not in st.session_state:
    st.session_state.question = EXAMPLES[0]

ask, write = st.container(key="card_ask").tabs(["Ask a question", "Write a query (JSON)"])
with ask:
    st.text_input("Question", key="question", label_visibility="collapsed",
                  placeholder="e.g. turnovers in our own half that led to a shot within 10 seconds")
    st.pills("Examples", EXAMPLES, label_visibility="collapsed", key="example", on_change=use_example)
    parser = st.radio("Parser", PARSERS, horizontal=True, key="parser",
                      help="The rule-based parser reads fixed phrases. The LLM parser sends the question to an "
                           "Anthropic model and falls back to the rule-based parser if it fails. It uses the API "
                           "key of whoever runs the app: set your own ANTHROPIC_API_KEY and LLM_MODEL on your "
                           "machine before starting it.")
    with st.expander("How to ask"):
        st.markdown(GUIDE)
with write:
    raw = st.text_area("JSON query", height=160, key="raw_query",
                       placeholder='{"event": {"action": "shot", "header": true, "our_team": true}}')
    use_json = st.toggle("Search with this JSON query instead of the question", value=False)

query, unparsed, corrected, llm_result, results, error = None, [], {}, None, None, None
try:
    if use_json:
        query = json.loads(raw)
        results = search(query, g)
    elif st.session_state.question.strip():
        query, unparsed, corrected, llm_result = read_question(st.session_state.question, parser)
        results = search(query, g)
except json.JSONDecodeError as e:
    error = f"That is not valid JSON: {e}"
except (ParseError, QueryError) as e:
    error = str(e)

if error:
    st.error(error)
    st.stop()
if results is None:
    st.stop()

with st.expander("Query", expanded=False):
    st.code(json.dumps(query, indent=2), language="json")
if llm_result is not None:
    if llm_result.parser == "llm":
        tries = "first attempt" if llm_result.attempts == 1 else f"{llm_result.attempts} attempts"
        st.caption(f"Read by the LLM parser ({tries}).")
    else:
        st.warning(f"The LLM parser was not used: {llm_result.note}. The rule-based parser answered.")
if corrected:
    st.info("Read " + ", ".join(f"\"{a}\" as \"{b}\"" for a, b in corrected.items()))
if unparsed:
    st.warning("Words the parser did not use: " + ", ".join(unparsed))

if results.empty:
    st.subheader("0 moments")
    st.info("Nothing matches this question. Open the query above to see how it was read.")
    st.stop()

# The moments on the left, the chosen one on the right, so picking a row shows it straight away.
left, right = st.columns([5, 6], gap="medium")
left, right = left.container(key="card_moments"), right.container(key="card_moment")
with left:
    st.subheader(f"{len(results):,} moment{'' if len(results) == 1 else 's'}")
    shown = results.head(MAX_ROWS)
    if len(results) > MAX_ROWS:
        st.caption(f"Showing the first {MAX_ROWS:,} in date order.")
    table = pd.DataFrame({
        "Match": shown.match,
        "Time": [time_label(r) for r in shown.itertuples()],
        "Players": shown.players,
        "Outcome": shown.outcome,
        "Half": shown.period,
        "Duration (s)": shown.duration_s,
    })
    selection = st.dataframe(table, hide_index=True, width="stretch", height=min(320, 35 * len(table) + 38),
                             on_select="rerun", selection_mode="single-row", key="results",
                             column_config={"Match": st.column_config.Column(width=230)})
    rows = selection.selection.rows
    chosen = shown.iloc[rows[0] if rows else 0]

    first_steps = tags.loc[[s[0] for s in results.steps]]
    fig = plot_overview(first_steps, title=f"Where the {len(results):,} moment{'' if len(results) == 1 else 's'} started (we attack left to right)",
                        colours=colours)
    st.pyplot(fig)
    plt.close(fig)
with right:
    span = tags.loc[chosen.span]
    events = moment_events(span)
    n = len(events)
    # A new moment opens on the whole move; the buttons and slider step through it.
    moment_key = "|".join(chosen.steps)
    if st.session_state.get("moment") != moment_key:
        st.session_state.moment = moment_key
        st.session_state.frame = n

    def go_to(frame):
        st.session_state.frame = max(1, min(n, frame))

    if n > 1:
        start, back, forward, whole = st.columns(4)
        start.button("Start", on_click=go_to, args=(1,), width="stretch")
        back.button("Back", on_click=lambda: go_to(st.session_state.frame - 1), width="stretch")
        forward.button("Next", on_click=lambda: go_to(st.session_state.frame + 1), width="stretch")
        whole.button("End", on_click=go_to, args=(n,), width="stretch")
        st.slider("Event", 1, n, key="frame", label_visibility="collapsed")
    frame = st.session_state.frame if n > 1 else 1
    title = f"{chosen.match}, {time_label(chosen)}, event {frame} of {n} (we attack left to right)"
    fig = plot_moment(span, list(chosen.steps), title=title, upto=frame, colours=colours)
    st.pyplot(fig)
    plt.close(fig)

    current = events.iloc[frame - 1]
    step = list(chosen.steps).index(current.name) + 1 if current.name in chosen.steps else None
    st.markdown(f"**{describe.headline(current)}**" + (f" (step {step} of the question)" if step else ""))
    st.markdown("  \n".join(f"{label}: {text}" for label, text in describe.facts(current)))
    for tag, why in describe.tags(current):
        st.markdown(f":green-badge[{tag}] {why}")

    with st.expander("All events of this moment"):
        st.dataframe(pd.DataFrame({
            "#": range(1, n + 1),
            "Step": [str(list(chosen.steps).index(e) + 1) if e in chosen.steps else "" for e in events.index],
            "Time": [time_label(r) for r in events.itertuples()],
            "Team": events.team,
            "Player": events.player,
            "Action": events.action,
            "Outcome": events.outcome_detail.fillna(events.outcome).fillna(""),
        }), hide_index=True, width="stretch", height=240)

index = g.graph["similarity"]
match_label = {d["match_id"]: f"{d['date']} {d['home_team']} {d['home_score']}-{d['away_score']} {d['away_team']}"
               for _, d in g.nodes(data=True) if d["kind"] == "match"}
moment_possessions = list(dict.fromkeys((int(tags.loc[e, "match_id"]), int(tags.loc[e, "possession"]))
                                        for e in chosen.steps))
comparable = [p for p in moment_possessions if p in index]

with st.container(key="card_similar"):
    st.subheader("Similar situations")
    if not comparable:
        st.caption("The possessions of this moment are too short to compare (fewer than "
                   f"{index.config.min_actions} actions by the team on the ball).")
    else:
        def possession_label(key):
            row = index.table.loc[key]
            return f"{row.team} possession from {row.minute}:{row.second:02d} ({row.actions} actions, {row.duration_s} s)"

        # The last step's possession is where the moment ended (e.g. the shot); the others can be chosen.
        key = comparable[-1] if len(comparable) == 1 else st.selectbox(
            "Possession to compare", comparable[::-1], format_func=possession_label)
        if st.toggle("Find similar situations", key="find_similar",
                     help="Possessions across the season with the most similar ball route, tempo and start. "
                          "How they ended is not part of the comparison, so you can see how often such moves "
                          "lead to a shot or a goal."):
            neighbours = index.similar(*key, k=10)
            st.markdown(f"**{possession_label(key)}**: {summary_line(neighbours)}")

            def ending(r):
                return ("goal" if r.goal else f"shot ({r.xg:.2f} xG)" if r.shot else "lost the ball" if r.lost_ball
                        else "box entry" if r.box_entry else "other")

            st.dataframe(pd.DataFrame({
                "Match": [match_label[m] for m, _ in neighbours.index],
                "Time": [f"{r.minute}:{r.second:02d}" for r in neighbours.itertuples()],
                "Team": neighbours.team,
                "Actions": neighbours.actions,
                "Duration (s)": neighbours.duration_s,
                "Started": [s.replace("From ", "").lower() + (", regain" if r else "")
                            for s, r in zip(neighbours.start, neighbours.regain)],
                "Ended": [ending(r) for r in neighbours.itertuples()],
                "Distance": neighbours.distance,
            }), hide_index=True, width="stretch")
            shown_keys = [key] + list(neighbours.index[:5])
            fig = plot_routes([index.paths[k] for k in shown_keys],
                              ["This possession"] + [f"{match_label[m][11:]} {index.table.loc[(m, p)].minute}'"
                                                     for m, p in neighbours.index[:5]],
                              [bool(index.table.loc[k].shot) for k in shown_keys], colours=colours)
            st.pyplot(fig)
            plt.close(fig)
