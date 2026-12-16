"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { USERS, getKey, getUser, setKey, setUser } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Chat" },
  { href: "/approvals", label: "Approvals" },
  { href: "/audit", label: "Audit" },
  { href: "/evaluation", label: "Evaluation" },
];

export default function Nav() {
  const path = usePathname();
  const [user, setU] = useState("alice");
  const [custom, setCustom] = useState(false);
  useEffect(() => {
    const id = getUser().id;
    setU(id);
    setCustom(getKey(id) !== USERS.find((u) => u.id === id)?.key);
  }, []);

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
      <form
        className="who"
        onSubmit={(e) => {
          e.preventDefault();
          const input = e.currentTarget.elements.namedItem("key") as HTMLInputElement;
          setKey(user, input.value.trim());
          window.location.reload();
        }}
      >
        <label className="sr-only" htmlFor="key">API key for {user}</label>
        <input
          id="key"
          name="key"
          type="password"
          autoComplete="off"
          placeholder={custom ? "Custom key saved" : "Demo key in use"}
          className="key-input"
        />
        <button className="quiet key-save">Use key</button>
      </form>
    </header>
  );
}
