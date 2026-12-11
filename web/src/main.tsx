import "@mantine/core/styles.css";
import "./global.css";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { createQueryClient } from "./api";
import { createAppRouter } from "./router";

const root = document.getElementById("root");
if (root === null) throw new Error("index.html has no #root");
createRoot(root).render(<App queryClient={createQueryClient()} router={createAppRouter()} />);
