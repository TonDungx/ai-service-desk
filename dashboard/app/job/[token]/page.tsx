"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { api, CATEGORY, Status, usePoll } from "../../lib";

type Job = { id: number; category: string | null; address: string | null; details: string | null; preferred_time: string | null; contractor: string; status: Status };

export default function JobPage() {
  const { token } = useParams<{ token: string }>();
  const { data: job, error, reload } = usePoll<Job>(`/job/${token}`, 15000);
  const [problem, setProblem] = useState("");
  if (!job) return <main className="single"><p className={error ? "error" : ""}>{error?.message ?? "Loading the job"}</p></main>;
  return (
    <main className="single pink">
      <h1>Patchwork Home Repair (demo)</h1>
      <article className="sheet">
        <h2>Job {job.id} for {job.contractor}</h2>
        <dl>
          <div><dt>Type of work</dt><dd>{job.category ? CATEGORY[job.category]?.[0] : "Not given"}</dd></div>
          <div><dt>Address</dt><dd>{job.address ?? "Ask the office"}</dd></div>
          <div><dt>Problem</dt><dd>{job.details ?? "Ask the office"}</dd></div>
          <div><dt>Preferred time</dt><dd>{job.preferred_time ?? "Ask the office"}</dd></div>
        </dl>
        {job.status === "approved" ? (
          <button className="btn main" onClick={() => api(`/job/${token}/accept`, {}).then(reload, (e) => setProblem(e.message))}>Accept this job</button>
        ) : job.status === "contractor_accepted" ? <p>You accepted this job. The office will confirm the visit with the customer.</p>
          : job.status === "cancelled" ? <p>This job was cancelled.</p>
          : <p><span className="stamp">Confirmed</span></p>}
        {problem && <p className="error" role="alert">{problem}</p>}
      </article>
    </main>
  );
}
