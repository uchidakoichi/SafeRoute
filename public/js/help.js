// 説明のページ（help.html）: リンク先（#privacy など）の節を開いて、そこへ送る。
function openTarget() {
  const el = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (!el) return;
  for (let d = el.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
  el.scrollIntoView();
}
addEventListener("hashchange", openTarget);
// 同じリンクをもう一度押したとき（hashchange が起きない）も開く
document.addEventListener("click", (e) => {
  const a = e.target.closest('a[href^="#"]');
  if (a && a.getAttribute("href") === location.hash) openTarget();
});
openTarget();
