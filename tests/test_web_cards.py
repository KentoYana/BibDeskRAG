"""Exercise the shipped GUI with generated data, no browser or real Skim."""

from importlib.resources import files
import shutil
import subprocess

import pytest


# Record requests and timers without opening a server or waiting for real time.
DOM = r"""
import assert from "node:assert/strict";
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.listeners = {}; }
  append(...children) { this.children.push(...children); }
  addEventListener(event, fn) { this.listeners[event] = fn; }
  setAttribute(name, value) { this[name] = String(value); }
  async click() {
    assert.equal(this.tag, "button");
    assert.equal(this.type, "button");
    assert.ok(!this.disabled);
    await this.listeners.click();
  }
}
const listeners = {};
const document = {
  createElement: tag => new Element(tag),
  querySelector: () => ({content: "token"}),
  getElementById: () => new Element("input"),
  addEventListener(type, callback) { listeners[type] = callback; },
};
const location = {hash: ""};
let now = 0;
const performance = {now: () => now};
const timers = [];
const setTimeout = (fn, delay) => timers.push({fn, delay});
const requests = [];
async function fetch(path, options) {
  if (path === "/api/activity") assert.equal(options.headers["X-CSRF-Token"], "token");
  if (path !== "/api/status") requests.push([path, options.method, JSON.parse(options.body)]);
  return {ok: true, json: async () => ({status: {counts: {}, settings: {}}})};
}
"""


CARD_CHECKS = r"""
const main = {attachment_id: 1, name: "main.pdf", exists: true, can_open: true, file_path: "/a/main.pdf"};
const other = {...main, attachment_id: 2, name: "<data>.PDF", file_path: "/b/<data>.PDF"};
const duplicate = {...main, attachment_id: 3, file_path: "/c/main.pdf"};
const missing = {...main, attachment_id: 4, name: "gone.pdf", file_path: "/d/gone.pdf", exists: false, can_open: false};
const csv = {attachment_id: 5, name: "table.csv", exists: true, can_open: false};
const hit = (id, page) => ({source_type: "pdf", attachment_id: id, chunk_id: page, page_start: page, page_end: page});
const group = (node, cls) => node.children.find(child => child.className === cls);
const open = node => node.children.find(child => child.textContent === "Open in Skim");
function card(attachments, hits = [], mode = "keyword") {
  const article = renderCard({paper: {citekey: "Example"}, attachments, hits}, mode);
  const actions = group(article, "actions");
  assert.ok(actions.children.some(child => child.textContent === "Copy citekey"));
  return {article, actions, top: open(actions)};
}
async function expectOpen(control, id, body = {}) {
  await control.click();
  assert.deepEqual(requests.splice(0), [[`/api/attachments/${id}/open`, "POST", body]]);
}
async function choices({actions, top}) {
  const list = group(actions, "skim-choices");
  assert.ok(list.hidden);
  assert.equal(top["aria-expanded"], "false");
  await top.click();
  assert.deepEqual(requests, []);
  assert.equal(top["aria-expanded"], "true");
  assert.ok(!list.hidden);
  return list.children.filter(child => child.tag === "button");
}

for (const attachments of [[], [missing], [csv], [missing, csv]]) {
  const {top} = card(attachments);
  assert.ok(!top || top.disabled);
}
for (const mode of ["keyword", "semantic", "similar"]) {
  const {top} = card([missing, csv, main], [{source_type: "metadata"}], mode);
  await expectOpen(top, 1);
}
const recovered = {...hit(2, 7), extraction_method: "pdftotext",
                   extraction_warning: "Page 7: pdftotext (font-conflict) recovered, verify text"};
const result = card([main, other], [{source_type: "metadata"}, recovered, hit(2, 9)]);
await expectOpen(result.top, 2);
const excerpts = result.article.children.filter(child => child.className === "excerpt");
assert.match(group(excerpts[1], "provenance").textContent, /pdftotext.*PDF pages 7–7/);
assert.equal(group(excerpts[1], "warning hint").textContent, recovered.extraction_warning);
await expectOpen(excerpts[1].children.find(child => child.textContent === "Open page 7 in Skim"), 2, {page: 7});
const rows = group(result.article, "attachments").children.filter(child => child.className === "attachment");
await expectOpen(open(rows[0]), 1);
await expectOpen(open(rows[1]), 2);

const matches = await choices(card([main, other, duplicate, missing], [hit(1, 4), hit(2, 8), hit(1, 5)]));
assert.deepEqual(matches.map(m => m.textContent), [main.name, other.name]);
await expectOpen(matches[1], 2);
const same = await choices(card([main, duplicate, csv, missing]));
assert.deepEqual(same.map(m => m.textContent), [main.file_path, duplicate.file_path]);
await expectOpen(same[1], 3);
const fallback = await choices(card([missing, other], [hit(4, 7)]));
assert.equal(fallback.length, 1);
await expectOpen(fallback[0], 2);
"""


ACTIVITY_CHECKS = r"""
const event = {isTrusted: true, target: {value: "private", closest: () => true}};
const signal = ["/api/activity", "POST", {}];
listeners.input({...event, isTrusted: false});
assert.deepEqual(requests, []); // Neither startup nor synthetic events signal activity.
assert.deepEqual(timers, []);
listeners.input(event);
assert.deepEqual(requests.splice(0), [signal]);
now = 100;
for (let i = 0; i < 100; i++) listeners.scroll(event);
assert.deepEqual(requests, []);
assert.equal(timers.length, 1);
const trailing = timers.pop();
assert.equal(trailing.delay, 900);
now = 1000;
trailing.fn();
assert.deepEqual(requests.splice(0), [signal]);
for (const type of ["change", "copy", "click", "scroll"]) {
  now += 5000;
  listeners[type](event);
  assert.deepEqual(requests.splice(0), [signal]);
}
assert.deepEqual(timers, []); // No periodic keepalive.
"""


@pytest.mark.parametrize("checks", [CARD_CHECKS, ACTIVITY_CHECKS], ids=["skim", "activity"])
def test_gui_actions(checks):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js unavailable for GUI test")
    script = files("bibdesk_rag").joinpath("resources/web/app.js").read_text(encoding="utf-8")
    subprocess.run(
        [node, "--input-type=module", "-"],
        input="\n".join((DOM, script, checks)), encoding="utf-8", timeout=10, check=True,
    )
