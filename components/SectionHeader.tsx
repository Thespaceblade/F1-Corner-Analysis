import React from 'react'

type SectionHeaderProps = {
  title: string
  /** Controls or links that belong to the section, aligned to the right. */
  action?: React.ReactNode
}

/**
 * Header for a top-level page section: red marker, large title, and a rule across the
 * full width of the content it governs. Use `subsection-title` and `block-title`
 * (globals.css) for the levels below it.
 */
export default function SectionHeader({ title, action }: SectionHeaderProps) {
  return (
    <div className="section-header">
      <h2 className="section-title">{title}</h2>
      {action && <div className="section-header-action">{action}</div>}
    </div>
  )
}
