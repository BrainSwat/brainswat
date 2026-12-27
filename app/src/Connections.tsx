// The page "Connections": accounts, places where agents run commands, the operator's other computers and phones, and messages.
import { useEffect, useRef, type ReactNode } from "react";
import { GitHubCard, PhoneNotifyCard, TokensCard, useGitHub } from "./Connect";
import { EnvList } from "./Envs";
import { PhonesCard } from "./Phone";
import { TailscaleCard, useTailnet } from "./Tailnet";
import { T } from "./i18n";
import { useNodes } from "./query";
import { Page } from "./ui";
import { useWays } from "./ways";

const Group = ({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) => <section className="lkgrp"><h4>{title}{hint && <small>{hint}</small>}</h4>{children}</section>;

/** `at`: the part somebody was sent to; a new object each time, so that the second time leads there too. */
export function Connections({ at }: { at: { part: "tailscale" } | null }) {
  const github = useGitHub();
  const tailnet = useTailnet();
  const head = useRef<HTMLHeadingElement>(null);
  const been = useRef<typeof at>(null);
  const drawn = Boolean((github.status || github.error) && (tailnet.doc || tailnet.error)); // before that, what stands above it still grows
  useEffect(() => { if (at && at !== been.current && drawn) { been.current = at; head.current?.scrollIntoView({ block: "start" }); head.current?.focus({ preventScroll: true }); } }, [at, drawn]);
  return <Page title={T("连接", "Connections")}>
    <Group title={T("代码", "Code")}><div className="lks"><GitHubCard {...github} /><TokensCard /></div></Group>
    <Group title={T("环境", "Environments")} hint={T("Agent 可以在这些地方运行命令", "Places where agents may run commands")}><EnvList /></Group>
    <Group title={T("设备", "Devices")}><div className="lks"><TailscaleCard net={tailnet} nodes={useNodes()} onMachines={useWays().computers} head={head} /><PhonesCard net={tailnet} /></div></Group>
    <Group title={T("通知", "Messages")}><div className="lks"><PhoneNotifyCard /></div></Group>
  </Page>;
}
