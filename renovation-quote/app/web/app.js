const EXAMPLE = {
  name: "John Smith",
  email: "john@example.com",
  location: "Oslo",
  description:
    "I have a small leak under the bathroom sink. The paint on the ceiling is peeling, " +
    "and I would like to replace the current lights with LED spots. I have not decided " +
    "yet if I want to include the painting.",
};

// Each row of the drawing, and the nodes of the graph behind each box.
const STEPS = [
  [box("Manager", "Finds the services", "triage")],
  [
    box("Plumber", "Asks", "ask_plumber"),
    box("Electrician", "Asks", "ask_electrician"),
    box("Painter", "Asks", "ask_painter"),
  ],
  [box("Manager", "Makes one interview", "merge_questions", "open_details")],
  [person("customer", "Chooses and gives the details", "wait_details", "read_details")],
  [
    box("Plumber", "Estimates", "estimate_plumber"),
    box("Electrician", "Estimates", "estimate_electrician"),
    box("Painter", "Estimates", "estimate_painter"),
  ],
  [box("Calculator", "Adds it up", "calculate", "check_overlaps")],
  [
    person("Sarah", "Technical review", "open_technical", "wait_technical"),
    person("Michael", "Commercial review", "open_commercial", "wait_commercial"),
  ],
  [box("Manager", "Checks it all together", "evaluate", "consolidate", "open_proposal")],
  [person("customer", "Accepts and pays the deposit", "wait_proposal", "read_decision")],
  [box("Result", "", "contracted", "closed")],
];
const REVISION = box("Manager", "Sends it back to the specialists", "revise");

const LABELS = {
  idle: "Not started",
  running: "Working",
  waiting: "Waiting for a person",
  done: "Done",
  out: "Out of scope",
  failed: "Stopped",
};
const MAIL = {
  pending: "Waiting for an answer",
  answered: "Answered",
  expired: "Expired",
  canceled: "Canceled",
  "not sent": "Not sent yet",
};

const $ = (id) => document.getElementById(id);
let shown = "";

function box(who, what, ...nodes) {
  return { who, what, nodes };
}

function person(who, what, ...nodes) {
  return { who, what, nodes, human: true };
}

function element(tag, className, ...children) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  made.append(...children); // text, never HTML
  return made;
}

async function call(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`${response.status}`);
  return response.status === 202 ? null : response.json();
}

function stateOf(nodes, step) {
  const states = step.nodes.map((node) => nodes[node]).filter(Boolean);
  for (const state of ["failed", "waiting", "running", "out"]) {
    if (states.includes(state)) return state;
  }
  if (!states.length) return "idle";
  // The result has two nodes, and only one of them runs.
  return step.who === "Result" || states.length === step.nodes.length ? "done" : "running";
}

function drawStep(step, data) {
  const state = stateOf(data.nodes, step);
  const customer = data.request?.name.split(" ")[0] ?? "Customer";
  const what =
    step.who === "Result" && state === "done"
      ? { contracted: "Contracted", closed: "Closed" }[data.status]
      : step.what;
  const made = element(
    "div",
    `box ${state}${step.human ? " human" : ""}`,
    element("b", "", step.who === "customer" ? customer : step.who),
    element("span", "what", what ?? ""),
    element("span", "state", LABELS[state]),
  );
  return made;
}

function drawFlow(data) {
  const rows = STEPS.map((steps) => {
    const lanes = element("div", "lanes", ...steps.map((s) => drawStep(s, data)));
    lanes.style.setProperty("--lanes", steps.length);
    return element("li", "", lanes);
  });
  if (data.nodes.revise) {
    rows.splice(4, 0, element("li", "", drawStep(REVISION, data)));
  }
  $("steps").replaceChildren(...rows);
}

function drawMail(mail) {
  const row = element(
    "li",
    `mail ${mail.status.replace(" ", "-")}`,
    element("span", "face", mail.to[0]),
  );
  const body = element(
    "div",
    "",
    element("b", "", mail.to),
    element("span", "state", MAIL[mail.status]),
    element("p", "subject", mail.subject),
  );
  if (mail.url) {
    const link = element("a", "button", "Open the interview");
    Object.assign(link, { href: mail.url, target: "_blank", rel: "noopener" });
    body.append(element("p", "", mail.message), link);
  }
  if (mail.answers?.length) {
    const answers = mail.answers.map(({ question, answer }) => [
      element("dt", "", question),
      element("dd", "", answer),
    ]);
    const list = element("dl", "", ...answers.flat());
    const details = element("details", "", element("summary", "", "See the answers"), list);
    details.dataset.key = mail.key;
    body.append(details);
  }
  row.append(body);
  return row;
}

function draw(data) {
  const title = data.number ? `Quote no. ${data.number}` : "Quote";
  $("title").textContent = data.version > 1 ? `${title}, version ${data.version}` : title;
  $("headline").textContent = data.headline;
  $("failure").textContent = data.failure ?? "";
  $("retry").hidden = data.status !== "failed";
  drawFlow(data);

  const open = [...document.querySelectorAll("#inbox details[open]")].map((d) => d.dataset.key);
  // What somebody has to do comes first.
  const pending = data.inbox.filter((mail) => mail.status === "pending");
  const others = data.inbox.filter((mail) => mail.status !== "pending");
  $("inbox").replaceChildren(...[...pending, ...others].map(drawMail));
  for (const details of document.querySelectorAll("#inbox details")) {
    details.open = open.includes(details.dataset.key);
  }
  $("proposal").hidden = !data.proposal;
  // Made by our server, which escapes everything that people and models wrote.
  $("proposal").innerHTML = data.proposal ?? "";
  $("log").replaceChildren(...data.log.map((line) => element("li", "", line)));
}

async function refresh(now = false) {
  const id = location.hash.slice(1);
  if (!id) return;
  try {
    const data = await call(`/api/requests/${id}${now ? "?now=true" : ""}`);
    $("offline").hidden = true;
    if (id !== location.hash.slice(1)) return;
    const text = id + JSON.stringify(data);
    if (text !== shown) draw(data); // otherwise the page would lose focus and selection
    shown = text;
  } catch (error) {
    if (error.message === "404") location.hash = "";
    else $("offline").hidden = false;
  }
}

async function route() {
  const id = location.hash.slice(1);
  $("portal").hidden = Boolean(id);
  $("request").hidden = !id;
  $("new").hidden = !id;
  const { requests } = await call("/api/requests");
  const options = requests.map((r) => new Option(`Quote no. ${r.number}`, r.id));
  $("requests").replaceChildren(new Option("Open a request", ""), ...options);
  $("requests").value = id;
  $("requests").hidden = !requests.length;
  await refresh(true);
}

for (const [name, value] of Object.entries(EXAMPLE)) $("form").elements[name].value = value;

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("form").querySelector("button");
  button.disabled = true;
  try {
    const body = JSON.stringify(Object.fromEntries(new FormData($("form"))));
    const headers = { "Content-Type": "application/json" };
    const { id } = await call("/api/requests", { method: "POST", headers, body });
    $("offline").hidden = true;
    location.hash = id;
  } catch {
    $("offline").hidden = false;
  } finally {
    button.disabled = false;
  }
});
$("requests").addEventListener("change", (event) => (location.hash = event.target.value));
$("retry").addEventListener("click", async () => {
  await call(`/api/requests/${location.hash.slice(1)}/retry`, { method: "POST" });
  await refresh();
});
window.addEventListener("hashchange", route);
// Back from the tab of an interview: look for the answer at once.
window.addEventListener("focus", () => refresh(true));
setInterval(() => document.hidden || refresh(), 2000);
route();
