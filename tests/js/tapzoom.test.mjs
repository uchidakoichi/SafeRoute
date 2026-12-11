import { test } from "node:test";
import assert from "node:assert/strict";
import { isSecondTap, zoomForDrag, TAP_ZOOM } from "../../public/js/tapzoom.js";

test("second tap must be soon and close to the first", () => {
  const prev = { t: 1000, x: 100, y: 100 };
  assert.equal(isSecondTap(null, 1100, 100, 100), false);
  assert.equal(isSecondTap(prev, 1000 + TAP_ZOOM.maxGapMs, 110, 110), true);
  assert.equal(isSecondTap(prev, 1000 + TAP_ZOOM.maxGapMs + 1, 100, 100), false);
  assert.equal(isSecondTap(prev, 1100, 100 + TAP_ZOOM.maxDistPx + 1, 100), false);
});

test("dragging down zooms in, up zooms out, within limits", () => {
  assert.equal(zoomForDrag(14, TAP_ZOOM.pxPerLevel, 5, 18), 15);
  assert.equal(zoomForDrag(14, -TAP_ZOOM.pxPerLevel / 2, 5, 18), 13.5);
  assert.equal(zoomForDrag(17, 1000, 5, 18), 18);
  assert.equal(zoomForDrag(6, -1000, 5, 18), 5);
});
