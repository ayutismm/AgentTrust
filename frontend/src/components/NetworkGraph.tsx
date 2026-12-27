import { useNavigate } from "react-router-dom";
import type { NetworkOverview } from "../types";

export function NetworkGraph({ network }: { network: NetworkOverview }) {
  const navigate = useNavigate();
  const agents = network.agents;
  const count = Math.max(agents.length, 1);

  const width = 680;
  const height = 280;
  const cx = width / 2;
  const cy = height / 2;

  const positions = new Map<string, { x: number; y: number }>();
  agents.forEach((ag, idx) => {
    const angle = (idx / count) * Math.PI * 2 - Math.PI / 2;
    const rx = count <= 3 ? 210 : 235;
    const ry = count <= 3 ? 85 : 98;
    positions.set(ag.id, {
      x: cx + rx * Math.cos(angle),
      y: cy + ry * Math.sin(angle),
    });
  });

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-xl border border-navy-700 bg-navy-950 p-3">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-64 w-full min-w-[460px]"
          role="img"
          aria-label="Agent collaboration network graph"
        >
          <defs>
            <marker id="arrow-cyan" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
              <path d="M0,0 L8,4 L0,8 Z" fill="#50DFF2" />
            </marker>
          </defs>
          {network.edges.map((edge, i) => {
            const p1 = positions.get(edge.from_id);
            const p2 = positions.get(edge.to_id);
            if (!p1 || !p2) return null;
            const mx = (p1.x + p2.x) / 2;
            const my = (p1.y + p2.y) / 2;
            return (
              <g
                key={`${edge.task_id}-${i}`}
                className="cursor-pointer"
                onClick={() => navigate(`/tasks/${edge.task_id}`)}
              >
                <line
                  x1={p1.x}
                  y1={p1.y}
                  x2={p2.x}
                  y2={p2.y}
                  stroke={edge.status === "rejected" ? "#EF4444" : "#50DFF2"}
                  strokeWidth="2.5"
                  markerEnd="url(#arrow-cyan)"
                />
                <rect x={mx - 58} y={my - 11} width="116" height="22" rx="6" fill="#102237" stroke="#204066" />
                <text x={mx} y={my + 4} textAnchor="middle" fill="#EAF4FF" fontSize="10" fontFamily="monospace">
                  {edge.label.slice(0, 20)}
                </text>
              </g>
            );
          })}
          {agents.map((ag) => {
            const pos = positions.get(ag.id);
            if (!pos) return null;
            const stroke =
              ag.status !== "active"
                ? "#EF4444"
                : ag.role_template === "analyst"
                ? "#50DFF2"
                : ag.role_template === "verifier"
                ? "#10B981"
                : "#818CF8";
            return (
              <g
                key={ag.id}
                role="button"
                tabIndex={0}
                aria-label={`${ag.name}, ${ag.role_template}, reputation ${ag.reputation}, status ${ag.status}`}
                className="cursor-pointer focus:outline-none"
                onClick={() => navigate(`/agents/${ag.id}`)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    navigate(`/agents/${ag.id}`);
                  }
                }}
              >
                <rect x={pos.x - 68} y={pos.y - 26} width="136" height="52" rx="12" fill="#102237" stroke={stroke} strokeWidth="2" />
                <text x={pos.x} y={pos.y - 4} textAnchor="middle" fill="#EAF4FF" fontSize="12" fontWeight="600">
                  {ag.name.length > 18 ? `${ag.name.slice(0, 17)}…` : ag.name}
                </text>
                <text x={pos.x} y={pos.y + 14} textAnchor="middle" fill="#7DA3C9" fontSize="10" fontFamily="monospace">
                  {ag.role_template} · rep {ag.reputation}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      <div className="rounded-lg border border-navy-700/70 bg-navy-900/60 p-3">
        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-ice-400">
          Text equivalent · {network.edges.length} active handoff edge(s)
        </p>
        {network.edges.length === 0 ? (
          <p className="text-xs text-ice-400">No collaboration edges yet. Submit a synthetic task to watch autonomous discovery and signed handoffs.</p>
        ) : (
          <ul className="space-y-1 text-xs text-ice-200">
            {network.edges.map((edge, idx) => {
              const fromName = agents.find((a) => a.id === edge.from_id)?.name || edge.from_id.slice(0, 8);
              const toName = agents.find((a) => a.id === edge.to_id)?.name || edge.to_id.slice(0, 8);
              return (
                <li key={idx}>
                  <button
                    type="button"
                    onClick={() => navigate(`/tasks/${edge.task_id}`)}
                    className="text-left hover:text-cyanx-400 hover:underline"
                  >
                    {fromName} → {toName}: <span className="font-mono text-cyanx-400">{edge.label}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
