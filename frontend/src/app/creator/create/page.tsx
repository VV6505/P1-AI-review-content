import { CreatorStudio } from "@/features/studio/creator";
import { LocalP1Entry } from "@/features/p1-local/entry";

export default async function Page({ searchParams }: PageProps<"/creator/create">) {
  const query = await searchParams;
  const handoff = {
    url: typeof query.url === "string" ? query.url : undefined,
    template: typeof query.template === "string" ? query.template : undefined,
    ratio: query.ratio === "9:16" || query.ratio === "16:9" ? query.ratio : undefined,
    includeProductDemo: query.demo === "1" ? true : query.demo === "0" ? false : undefined,
  } as const;
  return process.env.P1_LOCAL_MODE === "1" || process.env.P1_CLOUD_MODE === "1"
    ? <LocalP1Entry key={JSON.stringify(handoff)} handoff={handoff} />
    : <CreatorStudio handoff={handoff} />;
}
