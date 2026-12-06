import { useEffect } from 'react';

/**
 * Material-style press ripple for every clickable control. Rendered once at
 * the app root; it works on top of regular React markup, so no component has
 * to opt in.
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
  if (rect.width === 0 || rect.height === 0) return;

  removeExistingRipple(host);

  const x = clientX - rect.left;
  const y = clientY - rect.top;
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

  const remove = () => layer.remove();
  wave.addEventListener('animationend', remove, { once: true });
  window.setTimeout(remove, 550);
}

function rippleFromCenter(host: HTMLElement) {
  const rect = host.getBoundingClientRect();
  addRipple(host, rect.left + rect.width / 2, rect.top + rect.height / 2);
}

export function InteractionFeedback() {
  useEffect(() => {
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

    const onPointerDown = (event: PointerEvent) => {
      if (event.button !== 0 || reduceMotion.matches) return;
      const host = findRippleHost(event.target);
      if (host) addRipple(host, event.clientX, event.clientY);
    };

    // Keyboard activation gets the same feedback as a tap or click.
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.repeat || reduceMotion.matches) return;
      if (event.key !== 'Enter' && event.key !== ' ') return;
      const host = findRippleHost(event.target);
      if (host) rippleFromCenter(host);
    };

    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  return null;
}
