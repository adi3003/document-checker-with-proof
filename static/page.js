// One case at a time: its documents on the left, answers, checks and values on the right.
let shown = null;        // the case, as the server sent it
let current = null;      // the id of the open document
let editing = null;      // the value that a person corrects: {name, words, page}

const WORDS = { ok: ["OK", ""], broken: ["Broken", "bad"], unclear: ["Please check", "wait"] };

function make(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

const openDocument = () => shown.documents.find((d) => d.id === current);

// ---------- Load ----------

async function work(text, action) {
  setStatus(text, "busy");
  try {
    await action();
    if ($("status").textContent === text) setStatus("");
  } catch (error) {
    setStatus(error.message, "error");
  }
}

function json(method, body) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

async function showCase(data) {
  shown = data;
  if (!shown.documents.some((d) => d.id === current)) { current = shown.documents[0]?.id ?? null; editing = null; }
  $("desk").hidden = !shown.documents.length;
  $("report").href = `/api/cases/${shown.id}/report`;
  drawTabs();
  drawPages();
  drawChecks();
  drawValues();
  if (shown.busy) {
    const left = shown.documents.filter((d) => ["waiting", "reading"].includes(d.status)).length;
    setStatus(`Reading, ${left} of ${shown.documents.length} documents left`, "busy");
    const id = shown.id;
    setTimeout(async () => {
      try {
        const next = await (await callApi(`/api/cases/${id}`)).json();
        if (shown && shown.id === id) await showCase(next);
      } catch (error) { setStatus(error.message, "error"); }
    }, 900);
  } else {
    const failed = shown.documents.filter((d) => d.status === "failed");
    if (failed.length) setStatus(failed.map((d) => `${d.name}: ${d.message}`).join(" "), "error");
    else setStatus("");
  }
}

async function upload(files) {
  if (!files.length) return;
  await work("Sending the files", async () => {
    if (!shown) shown = await (await callApi("/api/cases", json("POST", { name: files[0].name.replace(/\.[^.]+$/, "") }))).json();
    const form = new FormData();
    for (const file of files) form.append("files", file);
    await showCase(await (await callApi(`/api/cases/${shown.id}/files`, { method: "POST", body: form })).json());
  });
}

async function listCases() {
  const cases = await (await callApi("/api/cases")).json();
  $("old").hidden = !cases.length;
  $("cases").replaceChildren(new Option("choose a case", ""), ...cases.map((c) => new Option(`${c.id}: ${c.name} (${c.documents})`, c.id)));
}

// ---------- Left side: documents and pages ----------

function drawTabs() {
  $("documents").replaceChildren(...shown.documents.map((d) => {
    const tab = make("button", d.status === "done" ? d.title : d.name);
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-selected", d.id === current);
    tab.onclick = () => { current = d.id; editing = null; drawTabs(); drawPages(); drawValues(); };
    return tab;
  }));
  const d = openDocument(), about = $("about");
  about.replaceChildren();
  if (!d) return;
  about.append(make("span", `${d.name}, ${d.status === "done" ? `${d.pages.length} ${d.pages.length === 1 ? "page" : "pages"}` : d.message || d.status}`, "soft"));
  if (d.status === "done" && kinds) {
    const choose = make("select");
    choose.setAttribute("aria-label", "Kind of this document");
    choose.append(new Option("Other document", ""), ...Object.entries(kinds).map(([name, kind]) => new Option(kind.title, name)));
    choose.value = d.kind;
    choose.onchange = () => work("Reading the values again", async () => showCase(await (await callApi(`/api/documents/${d.id}/kind`, json("PUT", { kind: choose.value }))).json()));
    about.append(choose);
  }
  if (d.hidden) about.append(make("span", `${d.hidden} invisible words were ignored`, "tag bad"));
}

let drawn = "";
function drawPages() {
  const d = openDocument(), key = JSON.stringify([current, editing?.name, d?.pages.map((p) => p.id)]);
  if (key === drawn) return;   // while other documents are still read, the open page must not flicker
  drawn = key;
  $("pages").replaceChildren(...(d ? d.pages : []).map((page) => {
    const sheet = make("div", "", "sheet");
    sheet.id = `page-${page.id}`;
    const image = make("img");
    image.src = `/api/pages/${page.id}/image`;
    image.alt = `${d.name}, page ${page.number}`;
    image.width = page.width;
    image.height = page.height;
    sheet.append(image);
    return sheet;
  }));
}

function place(element, box, page) {
  const [x1, y1, x2, y2] = box;
  element.style.left = `${100 * x1 / page.width}%`;
  element.style.top = `${100 * y1 / page.height}%`;
  element.style.width = `${100 * (x2 - x1) / page.width}%`;
  element.style.height = `${100 * (y2 - y1) / page.height}%`;
}

// Open the right document and mark all places of a proof that are in it.
function showProof(item, all = [item], kind = "") {
  const d = shown.documents.find((one) => one.pages.some((p) => p.id === item.page));
  if (!d) return;
  if (d.id !== current) { current = d.id; editing = null; drawTabs(); drawPages(); drawValues(); }
  document.querySelectorAll(".mark").forEach((mark) => mark.remove());
  for (const one of all) {
    const page = d.pages.find((p) => p.id === one.page);
    if (!page) continue;
    const mark = make("div", "", `mark ${kind}`);
    place(mark, [one.box[0] - 5, one.box[1] - 4, one.box[2] + 5, one.box[3] + 4], page);
    $(`page-${page.id}`).append(mark);
    if (one === item) requestAnimationFrame(() => {
      const box = $("pages"), sheet = $(`page-${page.id}`);
      box.scrollTo({ top: sheet.offsetTop - box.offsetTop + sheet.clientHeight * one.box[1] / page.height - box.clientHeight / 3 });
    });
  }
}

function proofButtons(proof, kind) {
  const row = make("div", "", "places");
  row.append(...proof.map((item) => {
    const button = make("button", `${item.label}: ${item.text}`, "place");
    button.type = "button";
    button.onclick = () => {
      document.querySelectorAll(".place.on").forEach((b) => b.classList.remove("on"));
      button.classList.add("on");
      showProof(item, proof, kind);
    };
    return button;
  }));
  return row;
}

// ---------- Right side ----------

function drawChecks() {
  const order = { broken: 0, unclear: 1, ok: 2 }, count = { ok: 0, broken: 0, unclear: 0 };
  for (const check of shown.checks) count[check.status]++;
  $("summary").textContent = shown.checks.length ? `${count.broken} broken, ${count.unclear} to check by you, ${count.ok} fine` : "The checks start when all papers are read.";
  $("report").hidden = !shown.checks.length;
  $("checks").replaceChildren(...[...shown.checks].sort((a, b) => order[a.status] - order[b.status]).map((check) => {
    const row = make("div", "", "check"), text = make("div"), [word, colour] = WORDS[check.status];
    text.append(make("strong", check.text), make("p", check.why, "soft"));
    if (check.proof.length) text.append(proofButtons(check.proof, check.status === "ok" ? "ok" : ""));
    row.append(make("span", word, `tag ${colour}`), text);
    return row;
  }));
}

function drawValues() {
  const d = openDocument(), table = $("values");
  table.replaceChildren();
  $("which").textContent = d ? d.name : "";
  if (!d || d.status !== "done" || !kinds || !kinds[d.kind]) return;
  for (const name of Object.keys(kinds[d.kind].fields)) {
    const field = d.fields[name], row = table.insertRow();
    row.insertCell().textContent = name.replaceAll("_", " ");
    const value = row.insertCell(), change = row.insertCell();
    if (editing?.name === name) { drawEditor(d, value, change); continue; }
    if (field) {
      const button = make("button", field.text, "place");
      button.onclick = () => showProof(field);
      value.append(button);
      if (field.by === "person") value.append(" ", make("span", "by you", "tag"));
      else if (field.sure < 0.75) value.append(" ", make("span", "please check", "tag wait"));
      if (field.note) value.append(make("div", field.note, "soft"));
    } else value.append(make("span", "not found", "soft"));
    const button = make("button", "Change", "quiet");
    button.onclick = () => startEditing(name);
    change.append(button);
  }
}

// ---------- Correct a value by clicking words on the page ----------

async function startEditing(name) {
  const d = openDocument();
  editing = { name, words: [], page: null };
  drawValues();
  drawPages();
  setStatus("Click the right words on the page, or type the value.");
  for (const page of d.pages) {
    const { lines } = await (await callApi(`/api/pages/${page.id}/lines`)).json();
    if (editing?.name !== name || current !== d.id) return;
    for (const word of lines.flatMap((line) => line.words)) {
      const button = make("button", "", "word");
      button.type = "button";
      button.title = word.text;
      button.setAttribute("aria-label", word.text);
      place(button, word.box, page);
      button.onclick = () => chooseWord(button, word, page.id);
      $(`page-${page.id}`).append(button);
    }
  }
}

function chooseWord(button, word, page) {
  if (editing.page !== page) {   // a value stands on one page only
    editing.words = [];
    editing.page = page;
    document.querySelectorAll(".word.chosen").forEach((b) => b.classList.remove("chosen"));
  }
  const at = editing.words.indexOf(word);
  if (at < 0) editing.words.push(word); else editing.words.splice(at, 1);
  button.classList.toggle("chosen", at < 0);
  $("new-value").value = editing.words.map((w) => w.text).join(" ");
}

function drawEditor(d, value, change) {
  const input = make("input");
  input.type = "text";
  input.id = "new-value";
  input.setAttribute("aria-label", "Right value");
  input.value = d.fields[editing.name]?.text ?? "";
  const save = make("button", "Save"), cancel = make("button", "Cancel", "quiet");
  save.onclick = () => work("Saving", async () => {
    const words = editing.words, body = { value: input.value };
    if (words.length) {
      body.page = editing.page;
      body.box = [Math.min(...words.map((w) => w.box[0])), Math.min(...words.map((w) => w.box[1])), Math.max(...words.map((w) => w.box[2])), Math.max(...words.map((w) => w.box[3]))];
    }
    const next = await (await callApi(`/api/documents/${d.id}/fields/${editing.name}`, json("PUT", body))).json();
    editing = null;
    await showCase(next);
  });
  cancel.onclick = () => { editing = null; setStatus(""); drawPages(); drawValues(); };
  value.append(input);
  change.append(save, " ", cancel);
}

// ---------- Questions ----------

$("ask").onsubmit = async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question || !shown) return;
  $("send").disabled = true;
  const box = make("div", "", "answer");
  box.append(make("span", question, "soft"), make("div", "Looking for proof", "status busy"));
  $("answers").prepend(box);
  try {
    const reply = await (await callApi(`/api/cases/${shown.id}/ask`, json("POST", { question }))).json();
    box.replaceChildren(make("span", question, "soft"), make("strong", reply.answer), make("div", reply.why, "soft"));
    if (reply.proof.length) { box.append(proofButtons(reply.proof, "ok")); showProof(reply.proof[0], reply.proof, "ok"); }
    $("question").value = "";
  } catch (error) {
    box.replaceChildren(make("span", question, "soft"), make("div", error.message, "status error"));
  }
  $("send").disabled = false;
};

// ---------- Start ----------

let kinds = null;

$("files").onchange = (event) => { upload([...event.target.files]); event.target.value = ""; };
["dragenter", "dragover"].forEach((name) => $("drop").addEventListener(name, (e) => { e.preventDefault(); $("drop").classList.add("over"); }));
["dragleave", "drop"].forEach((name) => $("drop").addEventListener(name, (e) => { e.preventDefault(); $("drop").classList.remove("over"); }));
$("drop").addEventListener("drop", (e) => upload([...e.dataTransfer.files]));
$("sample").onclick = () => { current = null; $("answers").replaceChildren(); work("Making four invented scans", async () => showCase(await (await callApi("/api/sample", { method: "POST" })).json())); };
$("cases").onchange = () => { const id = $("cases").value; if (id) { $("answers").replaceChildren(); work("Opening", async () => showCase(await (await callApi(`/api/cases/${id}`)).json())); } };
$("new").onclick = () => { shown = null; drawn = ""; current = null; editing = null; $("desk").hidden = true; $("answers").replaceChildren(); setStatus("Add the files of the next case."); listCases(); };

(async () => {
  try {
    const health = await (await callApi("/api/health")).json();
    kinds = health.kinds;
    $("mode").textContent = health.mode === "llm" ? `Language model: ${health.model}` : "Demo mode: checks by rules, answers by search";
    await listCases();
  } catch (error) { setStatus(error.message, "error"); }
})();
