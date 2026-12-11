// 地図アプリによくあるタップのズーム（タッチだけ。マウスは Leaflet のまま）
// - ダブルタップ: 1 段拡大
// - ダブルタップしてそのまま上下になぞる: 下へなぞると拡大、上へなぞると縮小
// - 2 本の指でダブルタップ: 1 段縮小

// 自主基準（README の表）: 2 回目のタップと見なす間隔と距離、1 段の拡大に当たる指の移動、2 本指のタップの位置の差
export const TAP_ZOOM = { maxGapMs: 300, maxPressMs: 300, maxDistPx: 30, pxPerLevel: 100, moveThresholdPx: 8, twoFingerMaxDistPx: 60 };

// 1 回目のタップ（prev: {t, x, y}）のあとの押し下げが、2 回目のタップか
export function isSecondTap(prev, t, x, y, opt = TAP_ZOOM) {
  if (!prev) return false;
  return t - prev.t <= opt.maxGapMs && Math.hypot(x - prev.x, y - prev.y) <= opt.maxDistPx;
}

// なぞった縦の距離 dy（下が正）から倍率を決める
export function zoomForDrag(startZoom, dy, minZoom, maxZoom, opt = TAP_ZOOM) {
  return Math.min(maxZoom, Math.max(minZoom, startZoom + dy / opt.pxPerLevel));
}

// map: Leaflet の地図。el の中のタッチだけを見る（マウスは何もしない）
export function enableTapZoom(map, el, opt = TAP_ZOOM) {
  let lastTap = null;   // 1 回目のタップを離した時刻と位置
  let down = null;      // いま押している指（1 本だけのとき）
  let gesture = null;   // ズーム中: {id, startY, startZoom, anchor, moved}
  let swallowUntil = 0; // なぞってズームしたあとの click・dblclick を捨てる期限
  let frame = 0, pendingY = 0;
  // iPhone など touchstart のある端末では、Leaflet は地図を touch のイベントで動かす（pointer ではない）。
  // 2 回目のタップの指が離れるまで、touch のイベントも Leaflet に渡さない（渡すと地図が引っぱられて遠くへ流れる）
  let blockTouch = false;
  const touches = new Set();
  // 2 本の指のタップ: いま触れている 2 本 {t, start: Map(id→[x, y]), moved}、1 回目を離した時刻と中点
  let pair = null;
  let lastPairTap = null;

  const point = (e) => {
    const r = el.getBoundingClientRect();
    return globalThis.L.point(e.clientX - r.left, e.clientY - r.top);
  };

  function apply() {
    frame = 0;
    if (!gesture) return;
    const z = zoomForDrag(gesture.startZoom, pendingY - gesture.startY, map.getMinZoom(), map.getMaxZoom(), opt);
    map.setZoomAround(gesture.anchor, z, { animate: false });
  }

  function end(e) {
    touches.delete(e.pointerId);
    if (gesture && e.pointerId === gesture.id) {
      const g = gesture;
      gesture = null;
      if (frame) { cancelAnimationFrame(frame); frame = 0; }
      if (g.moved) {
        map.options.zoomSnap = g.zoomSnap;
        map.setZoomAround(g.anchor, Math.round(map.getZoom()));
        swallowUntil = performance.now() + 500;
      } else {
        // なぞらないダブルタップ: 1 段拡大（Leaflet のダブルタップの拡大は click から作られ、端末で動きが違うので使わない）
        map.options.zoomSnap = g.zoomSnap;
        if (e.type === "pointerup") map.setZoomAround(g.anchor, Math.min(map.getMaxZoom(), Math.round(map.getZoom()) + 1));
      }
      swallowUntil = performance.now() + 500;
      lastTap = null;
      return;
    }
    if (pair && pair.start.has(e.pointerId)) {
      pair.start.delete(e.pointerId);
      if (e.type !== "pointerup") pair.moved = true;
      if (pair.start.size === 0) {
        const p = pair;
        pair = null;
        const now = performance.now();
        if (!p.moved && now - p.t <= opt.maxPressMs) {
          if (isSecondTap(lastPairTap, now, p.mid[0], p.mid[1], { ...opt, maxDistPx: opt.twoFingerMaxDistPx })) {
            lastPairTap = null;
            const r = el.getBoundingClientRect();
            const anchor = globalThis.L.point(p.mid[0] - r.left, p.mid[1] - r.top);
            // Leaflet のピンチは指を離したとき（touchend）に倍率をそろえ直すので、そのあとで縮める
            setTimeout(() => map.setZoomAround(anchor, Math.max(map.getMinZoom(), Math.round(map.getZoom()) - 1)), 60);
            swallowUntil = now + 500;
          } else {
            lastPairTap = { t: now, x: p.mid[0], y: p.mid[1] };
          }
        } else {
          lastPairTap = null;
        }
      }
      return;
    }
    if (down && e.pointerId === down.id && e.type === "pointerup") {
      const short = performance.now() - down.t <= opt.maxPressMs && Math.hypot(e.clientX - down.x, e.clientY - down.y) < opt.maxDistPx;
      lastTap = short ? { t: performance.now(), x: e.clientX, y: e.clientY } : null;
    }
    down = null;
  }

  el.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "touch") return;
    // isPrimary は、ほかに触れている指が無いときの最初の指。届かなかった pointerup の残りを捨てる
    if (e.isPrimary) touches.clear();
    touches.add(e.pointerId);
    if (touches.size > 1) {
      // 2 本目の指: ピンチに任せる（2 本の指のタップかどうかは離したときに決める）
      if (gesture) { map.options.zoomSnap = gesture.zoomSnap; gesture = null; }
      blockTouch = false;
      lastTap = null;
      if (touches.size === 2 && down) {
        const start = new Map([[down.id, [down.x, down.y]], [e.pointerId, [e.clientX, e.clientY]]]);
        pair = { t: down.t, start, moved: false, mid: [(down.x + e.clientX) / 2, (down.y + e.clientY) / 2] };
      } else {
        pair = null; // 3 本目
      }
      down = null;
      return;
    }
    pair = null;
    // ズームで地図の画像が作り直されると、消えた要素に触れていた指の touchend は地図に届かない。
    // 次に指を置いたときに必ず解く
    blockTouch = false;
    if (gesture) { map.options.zoomSnap = gesture.zoomSnap; gesture = null; }
    const t = performance.now();
    if (isSecondTap(lastTap, t, e.clientX, e.clientY, opt)) {
      const anchor = point(e);
      gesture = { id: e.pointerId, startY: e.clientY, startZoom: map.getZoom(), anchor, moved: false, zoomSnap: map.options.zoomSnap };
      // Leaflet に渡さない（地図を動かさない）。指が地図の外へ出ても追う
      e.stopPropagation();
      blockTouch = true;
      try { el.setPointerCapture(e.pointerId); } catch { /* 取れなくても動く */ }
      return;
    }
    down = { id: e.pointerId, t, x: e.clientX, y: e.clientY };
  }, { capture: true });

  el.addEventListener("pointermove", (e) => {
    if (pair && pair.start.has(e.pointerId)) {
      const [x0, y0] = pair.start.get(e.pointerId);
      if (Math.hypot(e.clientX - x0, e.clientY - y0) > opt.maxDistPx) pair.moved = true;
    }
    if (!gesture || e.pointerId !== gesture.id) return;
    e.stopPropagation();
    e.preventDefault();
    if (!gesture.moved) {
      if (Math.abs(e.clientY - gesture.startY) < opt.moveThresholdPx) return;
      gesture.moved = true;
      map.closePopup();
      map.options.zoomSnap = 0; // なぞっている間は段の途中の倍率も使う
    }
    pendingY = e.clientY;
    if (!frame) frame = requestAnimationFrame(apply);
  }, { capture: true });

  // 地図の外で指を離したときも数え直す
  window.addEventListener("pointerup", end, { capture: true });
  window.addEventListener("pointercancel", end, { capture: true });

  // pointerdown は touchstart より先に届くので、ここで blockTouch はもう決まっている
  el.addEventListener("touchstart", (e) => { if (blockTouch) e.stopPropagation(); }, { capture: true, passive: true });
  el.addEventListener("touchmove", (e) => {
    if (!blockTouch) return;
    e.stopPropagation();
    if (e.cancelable) e.preventDefault();
  }, { capture: true, passive: false });
  const touchEnd = (e) => {
    if (!blockTouch) return;
    e.stopPropagation();
    if (e.touches.length === 0) blockTouch = false;
  };
  el.addEventListener("touchend", touchEnd, { capture: true });
  el.addEventListener("touchcancel", touchEnd, { capture: true });

  // タップでズームしたあとに届く click・dblclick（Leaflet のダブルタップの拡大・地点の選択）を捨てる
  const swallow = (e) => {
    if (performance.now() < swallowUntil) { e.stopPropagation(); e.preventDefault(); }
  };
  el.addEventListener("click", swallow, { capture: true });
  el.addEventListener("dblclick", swallow, { capture: true });

  // なぞっている間は true（途中の moveend で事故の点を読んだり位置を覚えたりしないため）
  return { active: () => !!(gesture && gesture.moved) };
}
