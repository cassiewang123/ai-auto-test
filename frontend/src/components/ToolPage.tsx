import { createContext, useContext, type ReactNode } from 'react';
import '../styles/tools-workspace.css';

const ToolEmbedContext = createContext(false);

export function ToolEmbedProvider({
  embedded = true,
  children,
}: {
  embedded?: boolean;
  children: ReactNode;
}) {
  return (
    <ToolEmbedContext.Provider value={embedded}>
      {children}
    </ToolEmbedContext.Provider>
  );
}

export default function ToolPage({
  icon,
  title,
  description,
  extra,
  children,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  extra?: ReactNode;
  children: ReactNode;
}) {
  const embedded = useContext(ToolEmbedContext);

  if (embedded) {
    return (
      <div className="tools-workspace tools-workspace--embedded">
        <div className="tools-embedded-bar">
          <div className="tools-page-description">{description}</div>
          {extra ? <div className="tools-page-extra">{extra}</div> : null}
        </div>
        {children}
      </div>
    );
  }

  return (
    <div className="tools-workspace">
      <div className="tools-page-header">
        <div className="tools-page-heading">
          <span className="tools-page-icon">{icon}</span>
          <div>
            <h1 className="tools-page-title">{title}</h1>
            <div className="tools-page-description">{description}</div>
          </div>
        </div>
        {extra ? <div className="tools-page-extra">{extra}</div> : null}
      </div>
      {children}
    </div>
  );
}
