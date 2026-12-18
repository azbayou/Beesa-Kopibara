import type React from 'react';
import { RefObject, useCallback, useEffect, useMemo, useRef } from 'react';
import { storefrontOverlayStack } from './overlayStack';

export interface UseDismissableOverlayOptions {
  open: boolean;
  onClose: () => void;
  priority: number;
  disabled?: boolean;
  containerRef?: RefObject<HTMLElement | null>;
  closeOnOutsideClick?: boolean;
}

export interface BackdropDismissProps {
  onMouseDown: (e: React.MouseEvent<HTMLElement>) => void;
  onClick: (e: React.MouseEvent<HTMLElement>) => void;
}

let activeOverlayCount = 0;

function handleDocumentKeyDown(event: KeyboardEvent): void {
  if (event.isComposing || event.key !== 'Escape') {
    return;
  }
  if (storefrontOverlayStack.dismissTopmost()) {
    event.preventDefault();
  }
}

function retainEscapeListener(): () => void {
  if (activeOverlayCount === 0 && typeof document !== 'undefined') {
    document.addEventListener('keydown', handleDocumentKeyDown);
  }
  activeOverlayCount += 1;

  let released = false;
  return () => {
    if (released) return;
    released = true;
    activeOverlayCount = Math.max(0, activeOverlayCount - 1);
    if (activeOverlayCount === 0 && typeof document !== 'undefined') {
      document.removeEventListener('keydown', handleDocumentKeyDown);
    }
  };
}

export function useDismissableOverlay({
  open,
  onClose,
  priority,
  disabled = false,
  containerRef,
  closeOnOutsideClick = false,
}: UseDismissableOverlayOptions): { backdropProps: BackdropDismissProps } {
  const idRef = useRef<symbol | null>(null);
  if (idRef.current === null) {
    idRef.current = Symbol('dismissable-overlay');
  }

  const onCloseRef = useRef(onClose);
  const disabledRef = useRef(disabled);
  const backdropMouseDownRef = useRef(false);

  onCloseRef.current = onClose;
  disabledRef.current = disabled;

  useEffect(() => {
    backdropMouseDownRef.current = false;
    if (!open) {
      return;
    }

    const overlayId = idRef.current as symbol;
    const unregisterOverlay = storefrontOverlayStack.register({
      id: overlayId,
      priority,
      onClose: () => onCloseRef.current(),
      isDismissable: () => !disabledRef.current,
    });
    const releaseEscape = retainEscapeListener();

    let removeOutsideListener: (() => void) | undefined;
    if (closeOnOutsideClick && containerRef && typeof document !== 'undefined') {
      const handleOutsideMouseDown = (event: MouseEvent) => {
        if (disabledRef.current || !storefrontOverlayStack.isTopmost(overlayId)) {
          return;
        }
        const container = containerRef.current;
        if (container && !container.contains(event.target as Node)) {
          onCloseRef.current();
        }
      };
      document.addEventListener('mousedown', handleOutsideMouseDown);
      removeOutsideListener = () => {
        document.removeEventListener('mousedown', handleOutsideMouseDown);
      };
    }

    return () => {
      removeOutsideListener?.();
      unregisterOverlay();
      releaseEscape();
    };
  }, [open, priority, closeOnOutsideClick, containerRef]);

  const handleBackdropMouseDown = useCallback((e: React.MouseEvent<HTMLElement>) => {
    backdropMouseDownRef.current = e.target === e.currentTarget;
  }, []);

  const handleBackdropClick = useCallback((e: React.MouseEvent<HTMLElement>) => {
    const shouldClose =
      backdropMouseDownRef.current &&
      e.target === e.currentTarget &&
      !disabledRef.current;
    backdropMouseDownRef.current = false;
    if (shouldClose) {
      onCloseRef.current();
    }
  }, []);

  const backdropProps = useMemo<BackdropDismissProps>(
    () => ({
      onMouseDown: handleBackdropMouseDown,
      onClick: handleBackdropClick,
    }),
    [handleBackdropMouseDown, handleBackdropClick]
  );

  return { backdropProps };
}
