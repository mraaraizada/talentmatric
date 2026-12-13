import React from 'react'

const paths = {
  right: <><path d="M4 12h15"/><path d="m13 6 6 6-6 6"/></>,
  left: <><path d="M20 12H5"/><path d="m11 6-6 6 6 6"/></>,
  diagonal: <><path d="M6 18 18 6"/><path d="M6 6h12v12"/></>,
  down: <><path d="M12 4v15"/><path d="m6 13 6 6 6-6"/></>,
  settings: <><path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="var(--acid)"/><circle cx="15" cy="17" r="3" fill="var(--acid)"/></>,
  scope: <><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/></>,
  search: <><circle cx="10.5" cy="10.5" r="6.5"/><path d="M16 16l4 4"/></>,
  brief: <><path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 12h7m-7 4h7"/></>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
  menu: <path d="M4 7h16M4 12h16M4 17h16"/>,
  plus: <path d="M12 5v14M5 12h14"/>,
  minus: <path d="M5 12h14"/>,
}

export function Icon({ name, size = 24 }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>
}

export function Burst({ size = 26, className }) {
  return <svg className={className} aria-hidden="true" width={size} height={size} viewBox="0 0 48 48" fill="currentColor"><path d="m24 0 4.2 14.1 12.8-7.1-7.1 12.8L48 24l-14.1 4.2 7.1 12.8-12.8-7.1L24 48l-4.2-14.1L7 41l7.1-12.8L0 24l14.1-4.2L7 7l12.8 7.1Z"/></svg>
}
