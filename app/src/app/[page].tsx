import { useLocalSearchParams } from "expo-router";
import { LedgerScreen } from "@/components/ledger";
export default function Page() {
  const { page } = useLocalSearchParams<{ page: string }>();
  return <LedgerScreen key={page} page={page} />;
}
