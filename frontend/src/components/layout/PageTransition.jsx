import React, { Suspense } from "react";
import { Outlet, useLocation } from "react-router-dom";
import "./page-motion.css";

/**
 * Shared route boundary.
 *
 * Motion is CSS only and always ends fully visible (animation-fill-mode: backwards, no hidden end state), so a slow
 * or failed data request can never leave a page transparent. Navigation keeps the old page on screen until the new
 * page file is ready; the skeleton below is only for the very first load of a page.
 */
export function PageTransition({ children, standalone = false }) {
  return <div className={`taskosphere-page-transition${standalone ? " taskosphere-page-transition--standalone" : ""}`}>{children}</div>;
}

export function PageSkeleton() {
  return (
    <div className="ts-skeleton" aria-busy="true" aria-label="Loading page">
      <div className="ts-skeleton__banner skeleton-shimmer" />
      <div className="ts-skeleton__row">
        <div className="skeleton-shimmer" /><div className="skeleton-shimmer" /><div className="skeleton-shimmer" /><div className="skeleton-shimmer" />
      </div>
      <div className="ts-skeleton__panel skeleton-shimmer" />
    </div>
  );
}

export function AnimatedOutlet() {
  const { pathname } = useLocation();
  return (
    <Suspense fallback={<PageSkeleton />}>
      <div key={pathname} className="ts-page-enter">
        <Outlet />
      </div>
    </Suspense>
  );
}
