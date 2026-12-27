// The planner asks with choices (F91): the open questions at the end of the talk, and what was asked where it was asked.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, q } from "./api";
import { T } from "./i18n";
import { choose, isAnswered, outcomeText, toSend, unpackPicks, write, type Picked } from "./picks";
import { State } from "./State";
import type { FeedCard, Outcome } from "./types";
import { Icon, Line, useAct, useSay } from "./ui";
import { setDraft, useDraft } from "./useDraft";

const LONGEST = 1000; // of an answer in own words, as the server has it

/** One question at a time, all answered with one click at the end. Until then nothing goes on, so what is chosen survives a look elsewhere. */
export function Ask({ card, conversationId, place, primary, onSent }: {
  card: FeedCard; conversationId: string; place: string; primary: boolean; onSent: () => Promise<unknown>;
}) {
  const questions = card.questions!;
  const kept = useDraft(place);
  const picks = useMemo(() => unpackPicks(questions, kept), [questions, kept]);
  const { busy, act } = useAct();
  const say = useSay();
  const [at, setAt] = useState(() => { const open = picks.findIndex((pick) => !isAnswered(pick)); return open < 0 ? questions.length - 1 : open; });
  const question = questions[at]!, pick = picks[at]!, last = at === questions.length - 1;
  const here = useRef<HTMLFieldSetElement>(null), soon = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(soon.current), []);
  const set = (next: Picked) => { clearTimeout(soon.current); setDraft(place, JSON.stringify(picks.map((old, i) => (i === at ? next : old)))); };
  /** The keyboard goes along, or it would be left on a button that is gone. */
  const go = (to: number) => { clearTimeout(soon.current); setAt(to); requestAnimationFrame(() => here.current?.focus({ preventScroll: true })); };
  const send = () => void act(async () => {
    const { accepted, state } = await api<{ accepted: boolean; state: Outcome }>(`/api/live/conversations/${q(conversationId)}/questions/${q(card.message_id!)}/answer`, "POST", { answers: toSend(picks) });
    setDraft(place, "");
    if (!accepted) say(state === "answered" ? T("在别处已经答过了，以那次为准", "Already answered elsewhere; that answer counts") : T(`没有用上：${outcomeText(state)}`, `Not used: ${outcomeText(state)}`), true);
    await onSent();
  });
  const on = () => { if (!busy && isAnswered(pick)) { if (last) send(); else go(at + 1); } };
  const kind = { type: question.multiple ? "checkbox" : "radio", name: `${card.message_id}-${at}` };
  return (
    <form className="m asks choices" aria-live="off" onSubmit={(e) => { e.preventDefault(); on(); }}>
      <header><State is="you" /><b><Line text={question.question} />{question.multiple && <small>{T("可多选", "Choose any number")}</small>}</b>
        {questions.length > 1 && <i aria-label={T(`第 ${at + 1} 个问题，共 ${questions.length} 个`, `Question ${at + 1} of ${questions.length}`)}>{at + 1}/{questions.length}</i>}</header>
      <fieldset key={at} ref={here} tabIndex={-1} disabled={busy} aria-label={question.question}>
        {/* A click on the only answer leads on; the arrow keys only pass by. */}
        {question.options.map((option, i) => <label key={i} className="row"><input {...kind} checked={pick.choices.includes(i)} onChange={(e) => { const clicked = (e.nativeEvent as MouseEvent).detail > 0; set(choose(question, pick, i)); if (clicked && !question.multiple && !last) soon.current = setTimeout(() => go(at + 1), 260); }} />
          <span><Line text={option.label} />{option.recommended && <em>{T("推荐", "Recommended")}</em>}<small><Line text={option.description} /></small></span><Icon name="check" /></label>)}
        <div className={`row own${pick.own ? " on" : ""}`}><textarea rows={1} maxLength={LONGEST} value={pick.text} placeholder={T("自己写…", "My own answer…")} aria-label={T(`自己写：${question.question}`, `My own answer: ${question.question}`)}
          onFocus={() => { if (pick.text.trim() && !pick.own) set(write(question, pick, pick.text)); }} onChange={(e) => set(write(question, pick, e.target.value))}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); on(); } }} /><Icon name="check" /></div>
      </fieldset>
      <footer>{at > 0 && <button type="button" className="ghost" disabled={busy} onClick={() => go(at - 1)}>{T("上一题", "Back")}</button>}
        <button className={!last ? "" : primary ? "you" : "pri"} disabled={busy || !isAnswered(pick)}>{last ? T("回答", "Answer") : T("下一题", "Next")}</button></footer>
    </form>
  );
}

/** In the place where it was asked, once it is settled: folded, with every option and a tick at what was chosen. */
export function Asked({ card, state, answers }: { card: FeedCard; state: Outcome; answers?: FeedCard["answers"] }) {
  const questions = card.questions!, one = questions.length === 1;
  return <details className="steps asked"><summary>{[one ? T(`问：${questions[0]!.question}`, `Asked: ${questions[0]!.question}`) : T(`问了 ${questions.length} 个问题`, `Asked ${questions.length} questions`), outcomeText(state)].filter(Boolean).join(" · ")}</summary>
    {questions.map((question, i) => <div key={i}>{!one && <p><Line text={question.question} /></p>}<ul>
      {question.options.map((option) => {
        const chosen = answers?.[i]?.chosen.includes(option.label);
        return <li key={option.label} aria-label={chosen ? T(`选了：${option.label}`, `Chosen: ${option.label}`) : undefined}>{chosen && <Icon name="check" />}<span><Line text={option.label} /><small><Line text={option.description} /></small></span></li>;
      })}
      {answers?.[i]?.text && <li><Icon name="check" /><span>{answers[i]!.text}</span></li>}</ul></div>)}
  </details>;
}

/** The operator's answer, with the question it belongs to. */
export const Answers = ({ of }: { of: NonNullable<FeedCard["answers"]> }) => <div className="m me answers">{of.map((answer, i) => (
  <p key={i}><small>{answer.question}</small>{[answer.chosen.join(T("、", ", ")), answer.text].filter(Boolean).join("\n")}</p>))}</div>;
