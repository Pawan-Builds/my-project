import { redirect } from "next/navigation";

/**
 * Clusters & environments is an older navigation alias. The live, supported
 * inventory and customer-side agent workflows live in Infrastructure.
 * Redirecting avoids rendering the retired static/planned placeholder screen.
 */
export default function ClustersPage() {
  redirect("/console/infrastructure");
}
