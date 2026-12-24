import { redirect } from "next/navigation";

/** The list of runs is the first page. */
export default function Page() {
  redirect("/runs");
}
