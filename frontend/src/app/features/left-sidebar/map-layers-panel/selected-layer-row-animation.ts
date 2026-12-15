/**
 * Enter and leave motion for the selected-layer rows, bound through `animate.enter` and
 * `animate.leave`. It uses the Web Animations API because a CSS keyframe cannot animate to or from
 * the rows' `auto` height in every supported browser.
 */
import type { AnimationCallbackEvent } from '@angular/core';

/** Angular asks to "enter" a row again when a reorder only moves it. */
const enteredRows = new WeakSet<Element>();

export function animateSelectedLayerRowEnter(event: AnimationCallbackEvent): void {
  const row = event.target as HTMLElement;
  if (enteredRows.has(row) || !canAnimate(row)) {
    enteredRows.add(row);
    event.animationComplete();
    return;
  }
  enteredRows.add(row);
  whenSettled(
    row.animate(
      [
        { height: '0px', opacity: 0, overflow: 'hidden' },
        { height: `${row.offsetHeight}px`, opacity: 1, overflow: 'hidden' },
      ],
      { duration: 220, easing: 'ease-out' },
    ),
    () => event.animationComplete(),
  );
}

export function animateSelectedLayerRowLeave(event: AnimationCallbackEvent): void {
  const row = event.target as HTMLElement;
  if (!canAnimate(row)) {
    release(event);
    return;
  }
  whenSettled(
    row.animate(
      [
        { height: `${row.offsetHeight}px`, overflow: 'hidden' },
        { height: '0px', opacity: 0, overflow: 'hidden' },
      ],
      // Holds the collapsed state until Angular removes the row, so it cannot flash back.
      { duration: 180, easing: 'ease-in', fill: 'forwards' },
    ),
    () => release(event),
  );
}

/**
 * Angular 21.2.1 never detaches a leaving element that `@for` has moved earlier, which would strand
 * a collapsed copy of a reordered row in the list. So this detaches the row itself. A later Angular
 * 21.2 patch release fixes the bug.
 */
function release(event: AnimationCallbackEvent): void {
  event.animationComplete();
  event.target.remove();
}

/** False where motion is unwanted (reduced-motion preference) or unsupported (jsdom). */
function canAnimate(row: HTMLElement): boolean {
  const view = row.ownerDocument.defaultView;
  return (
    typeof row.animate === 'function' &&
    !view?.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  );
}

/** A cancelled animation rejects `finished`; the row must still be released. */
function whenSettled(animation: Animation, done: () => void): void {
  animation.finished.then(done, done);
}
