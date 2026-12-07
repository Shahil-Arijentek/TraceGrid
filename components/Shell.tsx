'use client';
// UI shell: sidebar nav, header, degraded/error banners, section containers.
// Port of dashboard.py:770-1018 markup + switchNav (3348-3381).

import React, { useState, useEffect, useRef } from 'react';
import { usePoll } from '../lib/hooks';
import { fmtDateKey } from '../lib/format-client';
import type { StatsPayload } from '../lib/types';

type NavTab = 'overview' | 'flow' | 'tokens' | 'models' | 'sessions';

interface ShellProps {
  stats: ReturnType<typeof usePoll<StatsPayload>>;
  activeNav: NavTab;
  onNavChange: (tab: NavTab) => void;
  inspectorId: string | null;
  onInspect: (id: string) => void;
  onCloseInspector: () => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onExportCsv: () => void;
  trendRangeDays: number;
  onRangeChange: (days: number) => void;
  calendarOpen: boolean;
  onToggleCalendar: () => void;
  calendarLabel: string;
  calendarNode?: React.ReactNode;
  showReset?: boolean;
  onResetDate?: () => void;
  isLoading?: boolean;
  children?: React.ReactNode;
}

export function Shell({
  stats,
  activeNav,
  onNavChange,
  inspectorId,
  onInspect,
  onCloseInspector,
  searchQuery,
  onSearchChange,
  onExportCsv,
  trendRangeDays,
  onRangeChange,
  calendarOpen,
  onToggleCalendar,
  calendarLabel,
  calendarNode,
  showReset,
  onResetDate,
  isLoading,
  children,
}: ShellProps) {
  const headerTitleRef = useRef<HTMLSpanElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  // Port: tabTitles (3351-3356) + switchNav (3358-3370)
  const tabTitles: Record<NavTab, string> = {
    overview: 'Overview',
    flow: 'Orchestration',
    tokens: 'Tokens & Quota',
    models: 'Models & Tools',
    sessions: 'Sessions',
  };

  // Keyboard shortcuts: 1-5 for tabs, / for search focus
  useEffect(() => {
    const keyMap: Record<string, NavTab> = {
      '1': 'overview',
      '2': 'flow',
      '3': 'tokens',
      '4': 'models',
      '5': 'sessions',
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      const activeTag = (document.activeElement?.tagName || '').toUpperCase();
      const inInput = /INPUT|TEXTAREA|SELECT/.test(activeTag);

      // Tab switching: 1-5 (skip if in input or meta/ctrl held)
      if (keyMap[e.key] && !inInput && !e.metaKey && !e.ctrlKey) {
        onNavChange(keyMap[e.key]);
      }

      // Search focus: / key
      if (
        e.key === '/' &&
        document.activeElement !== searchInputRef.current &&
        !inInput
      ) {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [onNavChange]);

  // Port: renderFresh (1916-1923) — LIVE/STALE badge
  const generatedAt = stats.data?.generated_at;
  const parsed = generatedAt ? new Date(String(generatedAt).replace(' ', 'T')) : null;
  const isFresh =
    !stats.data?.degraded &&
    parsed &&
    !isNaN(parsed.getTime()) &&
    Date.now() - parsed.getTime() < 10000;

  return (
    <div className="app-shell">
      {/* Sidebar */}
      <aside className="sidebar">
        <div>
          <div className="sidebar-brand">
          <div className="brand-mark" style={{ background: '#1B1C20', borderColor: '#2D2F36', color: '#F4F4F5' }}>
            ⚡
          </div>
          <div className="brand-text">
            <h1>TraceGrid</h1>
            <span className="brand-sub">Telemetry &amp; Flow</span>
          </div>
        </div>

        <div className="sidebar-section-label">Main menu</div>
        <nav className="sidebar-nav">
          <button
            type="button"
            className={`nav-item ${activeNav === 'overview' ? 'is-active' : ''}`}
            data-nav="overview"
            onClick={() => onNavChange('overview')}
          >
            <span>Overview</span>
            <span className="nav-badge">All</span>
          </button>
          <button
            type="button"
            className={`nav-item ${activeNav === 'flow' ? 'is-active' : ''}`}
            data-nav="flow"
            onClick={() => onNavChange('flow')}
          >
            <span>Orchestration</span>
            <span className="nav-badge">{stats.data?.sessions?.length ?? 0}</span>
          </button>
          <button
            type="button"
            className={`nav-item ${activeNav === 'tokens' ? 'is-active' : ''}`}
            data-nav="tokens"
            onClick={() => onNavChange('tokens')}
          >
            <span>Tokens &amp; Quota</span>
          </button>
          <button
            type="button"
            className={`nav-item ${activeNav === 'models' ? 'is-active' : ''}`}
            data-nav="models"
            onClick={() => onNavChange('models')}
          >
            <span>Models &amp; Tools</span>
            <span className="nav-badge">{stats.data?.models?.length ?? 0}</span>
          </button>
          <button
            type="button"
            className={`nav-item ${activeNav === 'sessions' ? 'is-active' : ''}`}
            data-nav="sessions"
            onClick={() => onNavChange('sessions')}
          >
            <span>Sessions</span>
            <span className="nav-badge">{stats.data?.sessions?.length ?? 0}</span>
          </button>
        </nav>

        <div className="sidebar-section-label">General</div>
        <div className="sidebar-nav">
          <button
            type="button"
            className="nav-item"
            onClick={() => {
              const firstId = stats.data?.sessions?.[0]?.id;
              if (firstId) onInspect(firstId);
            }}
          >
            <span>Open Inspector</span>
            <span className="nav-badge">⌘I</span>
          </button>
          <button type="button" className="nav-item" onClick={onExportCsv}>
            <span>Export CSV</span>
            <span className="nav-badge">↓</span>
          </button>
        </div>
        </div>

        <div className="sidebar-status">
          <div className="sidebar-status-row">
            <span>
              <span className="kpi-live-dot"></span>Live telemetry
            </span>
            <span>5s poll</span>
          </div>
        </div>
      </aside>

      {/* Main column */}
      <div className="main-col">
        <header>
          <div className="header-left">
            <span ref={headerTitleRef} className="header-page-title">
              {tabTitles[activeNav]}
            </span>
            <div className="search-box">
              <svg
                width="13"
                height="13"
                viewBox="0 0 24 24"
                fill="none"
                stroke="#71717A"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <circle cx="11" cy="11" r="8" />
                <path d="m21 21-4.3-4.3" />
              </svg>
              <input
                ref={searchInputRef}
                type="search"
                placeholder="Search sessions, models, IDs…"
                aria-label="Search sessions and models"
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
              />
              <span className="search-kbd">/</span>
            </div>
          </div>

          <div className="header-meta">
            <div className="live-status">
              {isLoading || (!generatedAt && !stats.error) ? (
                <>
                  <span className="loader-inline-spin" aria-hidden="true" />
                  <span style={{ color: '#7dd3fc' }}>Syncing telemetry…</span>
                </>
              ) : (
                <>
                  <span className={`live-badge ${isFresh ? 'fresh' : 'stale'}`}>
                    {isFresh ? '● LIVE' : '● STALE'}
                  </span>
                  <span>
                    {generatedAt
                      ? 'updated ' + String(generatedAt).slice(11, 19) + ' · every 5s'
                      : 'Offline'}
                  </span>
                </>
              )}
            </div>

            <div className="range-pills" role="group" aria-label="Time range">
              {[
                { days: 7, label: '7D' },
                { days: 14, label: '14D' },
                { days: 30, label: '1M' },
                { days: 180, label: '6M' },
              ].map(({ days, label }) => (
                <button
                  key={days}
                  type="button"
                  className={`range-pill ${trendRangeDays === days ? 'is-active' : ''}`}
                  onClick={() => onRangeChange(days)}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="cal-popover-anchor">
              <button
                type="button"
                className="cal-trigger-btn"
                aria-expanded={calendarOpen}
                onClick={onToggleCalendar}
              >
                <svg
                  width="12"
                  height="12"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <rect width="18" height="18" x="3" y="4" rx="2" />
                  <path d="M16 2v4" />
                  <path d="M8 2v4" />
                  <path d="M3 10h18" />
                </svg>
                <span>{calendarLabel}</span>
                <svg
                  className="cal-trigger-chevron"
                  width="11"
                  height="11"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="m6 9 6 6 6-6" />
                </svg>
              </button>
              {calendarNode}
            </div>

            {showReset && (
              <button type="button" className="scn-reset-btn" onClick={onResetDate}>
                Reset
              </button>
            )}
          </div>
        </header>

        {isLoading || (!generatedAt && !stats.error) ? (
          <div className="top-loader-track" aria-hidden="true">
            <div className="top-loader-bar" />
          </div>
        ) : null}

        {/* Degraded banner */}
        {stats.data?.degraded && (
          <div className="degraded-banner">
            Showing last good data — the usage database could not be read just now.
          </div>
        )}

        {/* Error banner */}
        {stats.error && <div className="error-banner">{stats.error}</div>}

        {/* Main content area */}
        <main>{children}</main>

        <footer>Refreshes every 5 s · unified local agent telemetry &amp; quota</footer>
      </div>
    </div>
  );
}
