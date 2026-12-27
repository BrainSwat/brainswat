import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { PHONE } from "./frame";
import { T } from "./i18n";
import { get } from "./query";
import { State } from "./State";
import { exposedText } from "./tailnetText";

const OPTION = /(--[a-z-]+(?:=[a-z-]+| [\w.]+))/; // with its value, so that no line ends within one

/** A banner while devices of the Tailscale network can use this server without signing in, with what to do about it. */
export function Exposed() {
  const [more, setMore] = useState(false);
  const { data } = useQuery({
    queryKey: ["tailnet", "exposed"], queryFn: get<{ exposed: boolean }>("/api/live/tailnet/exposed"), enabled: !PHONE,
    refetchInterval: ({ state }) => (state.data?.exposed ? 15_000 : 300_000),
  });
  if (!data?.exposed) return null;
  const { text, todo } = exposedText();
  return <div className="banner exposed" role="alert"><State is="wait" /><span>{text}{more && <span className="h">{todo.split(OPTION).map((part, at) => (at % 2 ? <code key={at}>{part}</code> : part))}</span>}</span>
    <button type="button" className="link" aria-expanded={more} onClick={() => setMore(!more)}>{more ? T("收起", "Hide") : T("怎么办", "What to do")}</button></div>;
}
