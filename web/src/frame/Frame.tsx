import { Button, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { Outlet } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { errorMessage } from "../api";
import { statusOptions } from "../client/@tanstack/react-query.gen";
import { Busy } from "./Busy";
import { DatabaseBanner } from "./DatabaseBanner";
import { FirstStart } from "./FirstStart";
import classes from "./Frame.module.css";
import { TopBar } from "./TopBar";

/** The page every screen sits in; a problem that keeps the decks from being used takes its place. */
export function Frame() {
  const { data: status, error } = useQuery(statusOptions());
  return (
    <div className={classes.frame}>
      <Busy />
      {status !== undefined && <DatabaseBanner status={status} />}
      <TopBar ready={status?.problem === null} />
      {status?.problem === null && <Outlet />}
      {status === undefined && error !== null && (
        <Problem title="The app can't be reached." message={errorMessage(error)} />
      )}
      {status?.problem?.missing && <FirstStart />}
      {status?.problem && !status.problem.missing && (
        <Problem title={status.problem.title} message={status.problem.message}>
          <Text>{status.problem.hint}</Text>
          {status.problem.backup !== null && (
            <Text>Backup of your database: {status.problem.backup}</Text>
          )}
        </Problem>
      )}
    </div>
  );
}

function Problem(props: { title: string; message: string; children?: ReactNode }) {
  return (
    <main className={classes.content} role="alert">
      <Title order={1}>{props.title}</Title>
      <Text my="sm" style={{ whiteSpace: "pre-wrap" }}>
        {props.message}
      </Text>
      {props.children}
      <Button mt="md" onClick={() => window.location.reload()}>
        Reload
      </Button>
    </main>
  );
}
