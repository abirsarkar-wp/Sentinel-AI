"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { USERS, getUser, setUser } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Chat" },
  { href: "/approvals", label: "Approvals" },
  { href: "/audit", label: "Audit" },
  { href: "/evaluation", label: "Evaluation" },
];

export default function Nav() {
  const path = usePathname();
  const [user, setU] = useState("alice");
  useEffect(() => setU(getUser().id), []);

  return (
    <header className="bar">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true" />
        SentinelAI
      </div>
      <nav aria-label="Main">
        {LINKS.map((l) => (
          <Link key={l.href} href={l.href} aria-current={path === l.href ? "page" : undefined}>
            {l.label}
          </Link>
        ))}
      </nav>
      <label className="who">
        Signed in as
        <select
          value={user}
          onChange={(e) => {
            setUser(e.target.value);
            setU(e.target.value);
            window.location.reload();
          }}
        >
          {USERS.map((u) => (
            <option key={u.id} value={u.id}>
              {u.id} ({u.role})
            </option>
          ))}
        </select>
      </label>
    </header>
  );
}
