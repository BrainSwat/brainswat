// The team of a project: set up when it is new, and who else could join.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ToolMark, ToolRow } from "./AgentCard";
import { api, q } from "./api";
import { CodeFirst } from "./CodeComing";
import { PHONE } from "./frame";
import { T, lang } from "./i18n";
import { CopyTeam, noProgram } from "./CopyTeam";
import { SeeExample } from "./Example";
import { get } from "./query";
import { cliOf } from "./signIn";
import { MANAGED } from "./Tools";
import type { MachineNode, Offer, Project, Team } from "./types";
import { Dialog, useAct, useSay } from "./ui";

/** An agent that may join once the user agrees. */
function OfferLine({ offer, onAgree, busy }: { offer: Offer; onAgree: () => void; busy: boolean }) {
  return <div className="offer marked"><ToolMark tool={offer} /><div><p>{offer.binary === "codebuddy" ? T("这台电脑上还有 WorkBuddy。它做任务会用你账户的 credits，并把代码发给它的服务。", "WorkBuddy is on this computer too. Its tasks use your account's credits and send your code to its service.")
    : T(`这台电脑上还有 ${offer.name}。它的免费模型会把代码发给模型提供方。`, `${offer.name} is on this computer too. Its free models send your code to the model's provider.`)}</p>
    <div className="acts"><button disabled={busy} onClick={onAgree}>{T(`同意，让 ${offer.name} 加入`, `Agree and add ${offer.name}`)}</button></div></div></div>;
}

/** Agents on this computer that could join a team that is already working and need only the user's word. `team`: who is in it now;
 *  the list is read again when that changes, for an agent can also join in another place. */
export const Offers = (props: { projectId: string; team: string[]; onJoined: () => Promise<void> }) => !PHONE && <Offered {...props} />;
function Offered({ projectId, team, onJoined }: { projectId: string; team: string[]; onJoined: () => Promise<void> }) {
  const [found, setFound] = useState<Offer[]>([]);
  const { busy, act } = useAct();
  const url = `/api/live/projects/${q(projectId)}/team`;
  useEffect(() => { let here = true; void api<Team>(url).then((t) => { if (here) setFound(t.offers ?? []); }, () => undefined); return () => { here = false; }; }, [url, [...team].sort().join()]);
  return <>{found.filter((o) => o.need === "consent").map((o) => <OfferLine key={o.binary} offer={o} busy={busy} onAgree={() => void act(async () => {
    setFound((await api<Team>(url, "POST", { agreed: [o.binary] })).offers ?? []);
    await onJoined();
  })} />)}</>;
}

/** Shown until the project has a team that works. */
export function TeamSetup({ projectId, over, auto, nodes, refresh, teams = [], onCopied, onReady }: { projectId: string; over: boolean; auto: boolean; nodes: MachineNode[]; refresh: () => Promise<void>; teams?: Project[]; onCopied?: (team: Team) => void; onReady: () => Promise<void> }) {
  const [team, setTeam] = useState<Team | null>(null);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [agreed, setAgreed] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [nobody, setNobody] = useState(false); // no agent can work yet: the team waits for an installation or a sign-in
  const { busy, act } = useAct();
  const say = useSay();
  const url = `/api/live/projects/${q(projectId)}/team`;
  const here = useRef(true); // a set-up belongs to the card on screen: one that was replaced stops asking
  useEffect(() => { here.current = true; return () => { here.current = false; }; }, []);
  const set = (next: string[]) => act(async () => {
    setError("");
    setNobody(false);
    setAgreed(next);
    try {
      // The built-in Worker registers a moment after the server starts.
      for (let tries = 0; here.current; tries += 1) {
        try { setTeam(await api<Team>(url, "POST", { agreed: next })); break; } catch (err) {
          const now = await api<Team>(url);
          if (now.stage !== "none" && now.stage !== "failed") { setTeam(now); break; } // already under way
          if ((err as { detail?: { code?: string } }).detail?.code !== "no_node" || tries > 15) throw err;
          await new Promise((resolve) => setTimeout(resolve, 1000));
        }
      }
    } catch (err) {
      setOffers((err as { detail?: { offers?: Offer[] } }).detail?.offers ?? []);
      if ((err as { detail?: { code?: string } }).detail?.code === "no_agents") setNobody(true);
      else setError((err as Error).message);
    }
  });
  // Installed or signed in, here or in a terminal: the set-up goes on by itself once the computer reports it.
  const missing = offers.filter((o) => o.need !== "consent").map((o) => o.binary);
  useQuery({ queryKey: ["team", projectId, "offers"], enabled: nobody && !busy, staleTime: 0, gcTime: 0, refetchInterval: 1500, queryFn: async (at) => {
    const still = (await get<Team>(url)(at)).offers ?? [];
    if (missing.some((b) => !still.some((o) => o.binary === b))) void set(agreed); else setOffers(still);
    return null;
  } });
  const home = nodes.find((n) => n.is_embedded);
  const place = (o: Offer) => MANAGED.indexOf(cliOf(o.executor_type, o.binary));
  const waiting = nobody && home ? offers.filter((o) => o.need !== "consent" && place(o) >= 0).sort((a, b) => Number(b.need === "login") - Number(a.need === "login") || place(a) - place(b))
    .flatMap((o) => home.discovered_tools.filter((t) => t.binary === o.binary && t.executor_type === o.executor_type)) : [];
  // With other teams to take over, the user chooses.
  useEffect(() => { void api<Team>(url).then((t) => { setTeam(t);
    if (t.stage !== "none" || teams.length) return;
    if (auto) void set([]);
    // WorkBuddy does not count: it joins only once the user agrees, and it cannot plan.
    else if (home && !home.discovered_tools.some((x) => MANAGED.includes(x.executor_type) && x.available && x.login_state !== "logged_out")) { setOffers(t.offers ?? []); setNobody(true); } }, (err: Error) => setError(err.message)); }, [projectId]);
  useEffect(() => { if (team) void api<Team>(url).then(setTeam, () => undefined); }, [lang]); // why it failed, in the language chosen now
  const stage = team?.stage ?? "none";
  const moving = stage === "starting_agents" || stage === "connecting_planner";
  const moved = useRef(false); // it was set up while this was on screen
  moved.current ||= moving;
  useEffect(() => { if (stage === "ready") { if (team && moved.current && noProgram(team)) say(noProgram(team), "keep"); void onReady(); } }, [stage]);
  useQuery({ queryKey: ["team", projectId, "stage"], enabled: moving, staleTime: 0, gcTime: 0, refetchInterval: 700, queryFn: async (at) => { setTeam(await get<Team>(url)(at)); return null; } });
  // A canvas someone drew without a planner is left as it is: nothing covers it, and the chat says what is missing.
  if (over && !error && !nobody && (!team || stage === "ready")) return null;
  return (
    <div className={over ? "veil" : "bare"}><div className="start">
      <b>{T("组建团队", "Set up the team")}</b><CodeFirst projectId={projectId} />
      {(team?.members ?? []).map((m) => <div key={m.agent_id} className={`st ${moving ? "run" : "ok"}`}><i /><ToolMark tile tool={{ ...m, binary: m.agent_id }} /><span>{m.name}{m.agent_id === team?.planner_id && T("，规划，也执行", ", plans and works")}</span></div>)}
      {nobody && <p>{T("还没有能干活的 Agent。登录或安装一个，团队会自己接着组建。", "No agent can work yet. Sign in to one or install one, and the set-up goes on by itself.")}</p>}
      {waiting.map((t) => <ToolRow key={t.executor_type + t.binary} node={home!} tool={t} refresh={refresh} />)}
      {nobody && <p className="h">{T("已经装好却没认出来？重启 BrainSwat 再看。", "Installed one, but it is not found? Restart BrainSwat.")}</p>}
      {stage === "none" && !error && !nobody && <p>{T("找出这台电脑上装好并登录的 Agent，连到这个项目。", "Finds the agents installed and signed in on this computer and connects them to the project.")}</p>}
      {stage === "starting_agents" && <p className="h">{T("正在启用 Agent…", "Starting the agents…")}</p>}
      {stage === "connecting_planner" && <p className="h">{T("正在接通规划者…", "Connecting the orchestrator…")}</p>}
      {(error || team?.error) && <p className="err" role="alert">{error || team?.error}</p>}
      {!moving && offers.filter((o) => o.need === "consent").map((o) => <OfferLine key={o.binary} offer={o} busy={busy} onAgree={() => void set([...agreed, o.binary])} />)}
      {!moving && stage !== "ready" && <div className="acts"><button className={nobody ? "" : "pri"} disabled={busy} onClick={() => void set(agreed)}>{error || nobody || stage === "failed" ? T("再试一次", "Try again") : T("组建团队", "Set up the team")}</button></div>}
      {!moving && stage === "none" && teams.length > 0 && <CopyTeam projectId={projectId} teams={teams} waiting={busy} onCopied={(made) => { onCopied?.(made); setTeam(made); }} />}
      {nobody && <SeeExample />}
    </div></div>
  );
}

export function SignIn({ onDone }: { onDone: () => void }) {
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const { busy, act } = useAct();
  return (
    <Dialog title={T("登录", "Sign in")} onClose={() => undefined}>
      <form onSubmit={(e) => { e.preventDefault(); void act(async () => {
        const res = await fetch("/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: token.trim() }) });
        if (res.ok) onDone(); else setError(res.status === 401 ? T("口令不对", "Wrong token") : T("登录失败", "Sign-in failed"));
      }); }}>
        <label htmlFor="token">{T("在运行 BrainSwat 的电脑上执行 bswat login，把口令贴在这里。", "Run bswat login on the computer that runs BrainSwat and paste the token here.")}</label>
        <input id="token" type="password" autoFocus value={token} onChange={(e) => setToken(e.target.value)} />
        {error && <p className="err" role="alert">{error}</p>}
        <div className="acts"><button className="pri" disabled={busy || !token.trim()}>{T("登录", "Sign in")}</button></div></form>
    </Dialog>
  );
}
