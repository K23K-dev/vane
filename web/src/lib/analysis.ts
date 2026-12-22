import { useEffect, useMemo, useState } from "react";
import type { Analyses } from "./analysis.worker";

type Reply<T> = {value: T} | {error: string};

// One job per worker lets a tab change or a new query stop the running computation.
async function offload<T>(name: keyof Analyses, args: readonly unknown[], signal: AbortSignal) {
  const worker = new Worker(new URL("./analysis.worker.ts", import.meta.url), {type: "module"});
  let cancel: () => void;
  try {
    return await new Promise<Reply<T>>((resolve, reject) => {
      cancel = () => reject(signal.reason);
      signal.addEventListener("abort", cancel, {once: true});
      worker.onmessage = event => resolve(event.data);
      worker.onerror = event => {
        event.preventDefault();
        reject(event.error);
      };
      worker.onmessageerror = reject;
      worker.postMessage({name, args});
    });
  } finally {
    signal.removeEventListener("abort", cancel!);
    worker.terminate();
  }
}

// Keep the fallback in the tab that already imports it, outside the opening bundle.
export function analysis<K extends keyof Analyses>(
  name: K, local: (...args: Parameters<Analyses[K]>) => ReturnType<Analyses[K]>,
) {
  type Args = readonly [...Parameters<Analyses[K]>];
  type Result = ReturnType<Analyses[K]>;

  async function run(args: Args, signal: AbortSignal): Promise<Result> {
    signal.throwIfAborted();
    if (typeof Worker === "undefined") return local(...args);
    let reply: Reply<Result>;
    try {
      reply = await offload<Result>(name, args, signal);
    } catch {
      // The browser may block worker scripts. Never replay a canceled computation.
      signal.throwIfAborted();
      return local(...args);
    }
    if ("error" in reply) throw new Error(reply.error);
    return reply.value;
  }

  function useResult(args?: Args) {
    const [finished, setFinished] = useState<{args: Args; value: Result} | {args: Args; error: unknown}>();
    const localOnly = typeof Worker === "undefined";
    const immediate = useMemo(() => localOnly && args ? local(...args) : undefined, [args, localOnly]);
    useEffect(() => {
      if (localOnly || !args) return;
      const controller = new AbortController();
      const { signal } = controller;
      void run(args, signal).then(value => {
        if (!signal.aborted) setFinished({args, value});
      }, error => {
        if (!signal.aborted) setFinished({args, error});
      });
      return () => controller.abort();
    }, [args, localOnly]);
    if (localOnly) return immediate;
    if (!finished || finished.args !== args) return;
    if ("error" in finished) throw finished.error;
    return finished.value;
  }

  return {run, useResult};
}
