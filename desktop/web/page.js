// What stands on this page comes from the program around it (desktop/src/page.rs), as text only. It answers by going to an
// address that the program catches; nothing is loaded there.
const $ = id => document.getElementById(id)

function add(to, tag, words, set) {
  const it = Object.assign(document.createElement(tag), set)
  if (words) it.textContent = words
  to.append(it)
  return it
}

function go(action) {
  const [path, side] = action.split("?side=")
  const chosen = side ?? new FormData($("page")).get("side")
  for (const button of document.querySelectorAll("button")) button.disabled = true
  location.href = `/do/${path}${chosen ? `?side=${encodeURIComponent(chosen)}` : ""}`
}

// said: {progress} or {title, text, choices: [{value, name, note, usable}], chosen, warn, command, detail, buttons: [[action, words]]}
window.bswatShow = said => {
  const asks = !("progress" in said)
  $("wait").hidden = asks
  $("page").hidden = !asks
  $("progress").textContent = said.progress ?? ""
  if (!asks) return
  for (const id of ["title", "text", "warn", "detail"]) {
    $(id).textContent = said[id] ?? ""
    $(id).hidden = !said[id]
  }
  $("choices").replaceChildren()
  for (const one of said.choices ?? []) {
    const label = add($("choices"), "label")
    add(label, "input", "", { type: "radio", name: "side", value: one.value, checked: one.value === said.chosen, disabled: one.usable === false })
    const words = add(label, "span")
    add(words, "b", one.name)
    add(words, "small", one.note)
  }
  $("choices").hidden = !said.choices
  $("line").hidden = !said.command
  $("command").textContent = said.command ?? ""
  $("copy").textContent = said.copy ?? ""
  $("copy").onclick = () => navigator.clipboard.writeText(said.command)
  $("buttons").replaceChildren()
  said.buttons.forEach(([action, words], index) => {
    const button = add($("buttons"), "button", words, { type: index ? "button" : "submit", className: index ? "" : "pri" })
    if (index) button.onclick = () => go(action)
  })
  $("page").onsubmit = event => {
    event.preventDefault()
    go(said.buttons[0][0])
  }
  const first = document.querySelector("input:checked") ?? document.querySelector("button.pri")
  first?.focus({ preventScroll: true })
}
