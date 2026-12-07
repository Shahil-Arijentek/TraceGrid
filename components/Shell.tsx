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
}

export function Shell({ stats, activeNav, onNavChange }: ShellProps) {
  const headerTitleRef = useRef<HTMLSpanElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [searchQuery, setSearchQuery] = useState('');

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
        <div className="sidebar-brand">
          <div className="brand-mark" style={{ background: '#1B1C20', borderColor: '#2D2F36', color: '#F4F4F5' }}>
            ⚡
          </div>
          <div className="brand-text">
            <h1>Agent Fleet</h1>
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
          <button type="button" className="nav-item">
            <span>Open Inspector</span>
            <span className="nav-badge">⌘I</span>
          </button>
          <button type="button" className="nav-item">
            <span>Export CSV</span>
            <span className="nav-badge">↓</span>
          </button>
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
                onChange={(e) => setSearchQuery(e.target.value)}
              />
              <span className="search-kbd">/</span>
            </div>
          </div>

          <div className="header-meta">
            <div className="live-status">
              <span className={`live-badge ${isFresh ? 'fresh' : 'stale'}`}>
                {isFresh ? '● LIVE' : '● STALE'}
              </span>
              <span>
                {generatedAt
                  ? 'updated ' + String(generatedAt).slice(11, 19) + ' · every 5s'
                  : 'Loading…'}
              </span>
            </div>

            <div className="range-pills" role="group" aria-label="Time range">
              <button type="button" className="range-pill" data-days="7">
                7D
              </button>
              <button type="button" className="range-pill is-active" data-days="14">
                14D
              </button>
              <button type="button" className="range-pill" data-days="30">
                1M
              </button>
              <button type="button" className="range-pill" data-days="180">
                6M
              </button>
            </div>

            <button type="button" className="scn-reset-btn" style={{ display: 'none' }}>
              Reset
            </button>
          </div>
        </header>

        {/* Degraded banner */}
        {stats.data?.degraded && (
          <div className="degraded-banner">
            Showing last good data — the usage database could not be read just now.
          </div>
        )}

        {/* Error banner */}
        {stats.error && <div className="error-banner">{stats.error}</div>}

        {/* Main content area */}
        <main>
          <div className="cards" data-section="overview tokens">
            {/* Summary cards will be rendered by Task 6 */}
          </div>

          <div className="token-usage-row" data-section="overview tokens">
            {/* Trend chart will be rendered by Task 7 */}
          </div>

          <div className="section-card" data-section="overview models">
            {/* Models table will be rendered by Task 6 */}
          </div>

          <div className="section-card" data-section="overview sessions">
            {/* Sessions table will be rendered by Task 6 */}
          </div>
        </main>

        <footer>Refreshes every 5 s · unified local agent telemetry &amp; quota</footer>
      </div>
    </div>
  );
}
