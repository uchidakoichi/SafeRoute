// 一度読んだデータを端末に残す Service Worker（sw.js）の登録と、新しい版の知らせ

export const offlineSupported = () => "serviceWorker" in navigator;

// onUpdate(apply): 新しい版の用意ができたとき。apply() で入れ替えて読み直す。
// 勝手には入れ替えない（出発地・目的地や結果が消えるため）。
export async function registerOffline(onUpdate) {
  if (!offlineSupported()) return;
  const sw = navigator.serviceWorker;
  // 手元では、直したファイルがすぐ出るように使わない（確かめるときは ?sw=1 を付ける）
  if (["localhost", "127.0.0.1", "[::1]"].includes(location.hostname) && !new URLSearchParams(location.search).has("sw")) {
    for (const r of await sw.getRegistrations()) await r.unregister();
    return;
  }
  const reg = await sw.register("sw.js", { updateViaCache: "none" });
  const offer = (w) => {
    // controller が無いのは初めて開いたとき。前の版が無いので知らせない
    if (!w || w.state !== "installed" || !sw.controller) return;
    onUpdate(() => {
      sw.addEventListener("controllerchange", () => location.reload(), { once: true });
      w.postMessage("skip-waiting");
    });
  };
  // 登録の返事より先に新しい版の用意が進んでいることがあるので、待っているもの・用意中のもの・これからのものを見る
  const track = (w) => {
    if (!w) return;
    offer(w);
    w.addEventListener("statechange", () => offer(w));
  };
  track(reg.waiting);
  track(reg.installing);
  reg.addEventListener("updatefound", () => track(reg.installing));
}
