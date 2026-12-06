import { useEffect } from 'react';

/**
 * Material-style press ripple for every clickable control. Rendered once at
 * the app root; it works on top of regular React markup, so no component has
 * to opt in.
 *
 * A touch press waits briefly before showing the wave: if the finger starts
 * scrolling or dragging, the gesture is cancelled and nothing flashes. Once a
 * press is recognised, the wave stays at full size until the pointer is
 * released, and only then fades out.
 */
const RIPPLE_TARGET = [
  'button',
  '[role="button"]',
  '[role="tab"]',
  '[role="switch"]',
  '[role="checkbox"]',
  '[role="radio"]',
  '[role="menuitem"]',
  '[role="option"]',
  'a[href]',
  'summary',
  '[data-ripple]',
].join(',');

const RIPPLE_IGNORE = 'input, textarea, select, [contenteditable="true"], [data-no-ripple]';

/** A short pause lets a touch scroll cancel the press before anything shows. */
const TOUCH_PRESS_DELAY_MS = 90;
/** Fingers are never perfectly still; ignore small jitter while holding. */
const MOVE_CANCEL_PX = 10;
/** Keep the wave on screen this long so quick taps stay visible. */
const MIN_VISIBLE_MS = 260;
/** Must match the opacity transition of .ripple-wave in index.css. */
const FADE_MS = 190;

interface PressState {
  pointerId: number;
  pointerType: string;
  host: HTMLElement;
  startX: number;
  startY: number;
  startedAt: number;
  layer: HTMLSpanElement | null;
  wave: HTMLSpanElement | null;
  startTimer?: number;
}

interface KeyboardState {
  key: string;
  startedAt: number;
  layer: HTMLSpanElement;
  wave: HTMLSpanElement;
}

function isDisabled(element: HTMLElement) {
  return (
    element.matches(':disabled') ||
    element.getAttribute('aria-disabled') === 'true' ||
    element.hasAttribute('data-disabled') ||
    element.closest('[data-no-ripple]') !== null
  );
}

function findRippleHost(target: EventTarget | null): HTMLElement | null {
  if (!(target instanceof Element) || target.closest(RIPPLE_IGNORE)) return null;

  const host = target.closest<HTMLElement>(RIPPLE_TARGET);
  if (!host || isDisabled(host)) return null;

  const style = window.getComputedStyle(host);
  // Inline text links get a normal hover state, not a floating rectangle.
  if (style.display === 'inline' || style.visibility === 'hidden') return null;

  return host;
}

function removeExistingRipple(host: HTMLElement) {
  for (const layer of host.querySelectorAll(':scope > .ripple-layer')) layer.remove();
}

function addRipple(host: HTMLElement, clientX: number, clientY: number) {
  const rect = host.getBoundingClientRect();
  if (rect.width === 0 || rect.height === 0) return null;

  removeExistingRipple(host);

  const x = Math.min(Math.max(clientX - rect.left, 0), rect.width);
  const y = Math.min(Math.max(clientY - rect.top, 0), rect.height);
  const radius = Math.hypot(
    Math.max(x, rect.width - x),
    Math.max(y, rect.height - y),
  );

  // The layer clips the growing wave to the control's own rounded shape.
  const layer = document.createElement('span');
  layer.className = 'ripple-layer';
  layer.setAttribute('aria-hidden', 'true');
  // A large surface (a whole card row) needs a much lighter wash than a button.
  const opacity = rect.width * rect.height > 9000 ? '0.14' : '0.28';
  layer.style.setProperty('--ripple-opacity', opacity);

  const wave = document.createElement('span');
  wave.className = 'ripple-wave';
  wave.style.width = `${radius * 2}px`;
  wave.style.height = `${radius * 2}px`;
  wave.style.left = `${x}px`;
  wave.style.top = `${y}px`;
  layer.append(wave);

  if (window.getComputedStyle(host).position === 'static') {
    host.style.position = 'relative';
  }
  host.append(layer);

  // Commit the initial scale/opacity before starting the transition.
  void wave.offsetWidth;
  wave.classList.add('is-active');

  return { layer, wave };
}

function fadeRipple(layer: HTMLSpanElement, wave: HTMLSpanElement) {
  if (!layer.isConnected) return;
  wave.style.opacity = '0';
  window.setTimeout(() => layer.remove(), FADE_MS + 30);
}

export function InteractionFeedback() {
  useEffect(() => {
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let press: PressState | null = null;
    let keyPress: KeyboardState | null = null;

    const finishPress = (active: PressState, cancelled: boolean) => {
      if (press !== active) return;
      press = null;
      if (active.startTimer !== undefined) window.clearTimeout(active.startTimer);

      if (cancelled) {
        active.layer?.remove();
        return;
      }

      if (!active.layer || !active.wave) {
        // A tap shorter than the scroll-recognition delay: still show feedback.
        const created = addRipple(active.host, active.startX, active.startY);
        if (created) {
          window.setTimeout(
            () => fadeRipple(created.layer, created.wave),
            MIN_VISIBLE_MS,
          );
        }
        return;
      }

      const { layer, wave } = active;
      const elapsed = performance.now() - active.startedAt;
      window.setTimeout(
        () => fadeRipple(layer, wave),
        Math.max(0, MIN_VISIBLE_MS - elapsed),
      );
    };

    const beginPress = (active: PressState) => {
      if (press !== active || active.layer) return;
      const created = addRipple(active.host, active.startX, active.startY);
      if (!created) {
        finishPress(active, true);
        return;
      }
      active.layer = created.layer;
      active.wave = created.wave;
      active.startedAt = performance.now();
    };

    const finishKeyboard = (active: KeyboardState, cancelled: boolean) => {
      if (keyPress !== active) return;
      keyPress = null;
      if (cancelled) {
        active.layer.remove();
        return;
      }
      const elapsed = performance.now() - active.startedAt;
      window.setTimeout(
        () => fadeRipple(active.layer, active.wave),
        Math.max(0, MIN_VISIBLE_MS - elapsed),
      );
    };

    const cancelAll = () => {
      if (press) finishPress(press, true);
      if (keyPress) finishKeyboard(keyPress, true);
    };

    const onPointerDown = (event: PointerEvent) => {
      if (event.button !== 0 || reduceMotion.matches) return;
      // A second pointer (pinch, multi-touch) must not add another wave.
      if (press) {
        finishPress(press, true);
        return;
      }

      const host = findRippleHost(event.target);
      if (!host) return;

      const active: PressState = {
        pointerId: event.pointerId,
        pointerType: event.pointerType,
        host,
        startX: event.clientX,
        startY: event.clientY,
        startedAt: 0,
        layer: null,
        wave: null,
      };
      press = active;

      // Touch/pen can turn into a scroll, so wait for the gesture to settle.
      if (event.pointerType === 'touch' || event.pointerType === 'pen') {
        active.startTimer = window.setTimeout(
          () => beginPress(active),
          TOUCH_PRESS_DELAY_MS,
        );
      } else {
        beginPress(active);
      }
    };

    const onPointerMove = (event: PointerEvent) => {
      const active = press;
      if (!active || event.pointerId !== active.pointerId) return;
      // A mouse may wander while the button is held; a touch gesture is a scroll.
      if (active.pointerType === 'mouse') return;
      const dx = event.clientX - active.startX;
      const dy = event.clientY - active.startY;
      if (dx * dx + dy * dy > MOVE_CANCEL_PX * MOVE_CANCEL_PX) {
        finishPress(active, true);
      }
    };

    const onPointerUp = (event: PointerEvent) => {
      if (press && event.pointerId === press.pointerId) finishPress(press, false);
    };

    const onPointerCancel = (event: PointerEvent) => {
      if (press && event.pointerId === press.pointerId) finishPress(press, true);
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.repeat || reduceMotion.matches) return;
      if (event.key !== 'Enter' && event.key !== ' ') return;
      if (press || keyPress) return;

      const host = findRippleHost(event.target);
      if (!host) return;

      const rect = host.getBoundingClientRect();
      const created = addRipple(
        host,
        rect.left + rect.width / 2,
        rect.top + rect.height / 2,
      );
      if (!created) return;

      keyPress = {
        key: event.key,
        startedAt: performance.now(),
        layer: created.layer,
        wave: created.wave,
      };
    };

    const onKeyUp = (event: KeyboardEvent) => {
      if (!keyPress || event.key !== keyPress.key) return;
      finishKeyboard(keyPress, false);
    };

    const onScroll = () => cancelAll();

    const onVisibilityChange = () => {
      if (document.visibilityState === 'hidden') cancelAll();
    };

    const onContextMenu = () => cancelAll();
    const onDragStart = () => cancelAll();

    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('pointermove', onPointerMove);
    document.addEventListener('pointerup', onPointerUp);
    document.addEventListener('pointercancel', onPointerCancel);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('keyup', onKeyUp);
    document.addEventListener('scroll', onScroll, { capture: true, passive: true });
    document.addEventListener('visibilitychange', onVisibilityChange);
    document.addEventListener('contextmenu', onContextMenu);
    document.addEventListener('dragstart', onDragStart);
    window.addEventListener('blur', cancelAll);

    return () => {
      cancelAll();
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('pointermove', onPointerMove);
      document.removeEventListener('pointerup', onPointerUp);
      document.removeEventListener('pointercancel', onPointerCancel);
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('keyup', onKeyUp);
      document.removeEventListener('scroll', onScroll, true);
      document.removeEventListener('visibilitychange', onVisibilityChange);
      document.removeEventListener('contextmenu', onContextMenu);
      document.removeEventListener('dragstart', onDragStart);
      window.removeEventListener('blur', cancelAll);
    };
  }, []);

  return null;
}
