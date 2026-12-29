import DataWorkspace from "../../components/DataWorkspace";

export default function StoresPage(){
  return <DataWorkspace
    title="My Stores"
    subtitle="Manage store records. Marketplace syncing stays disabled until official OAuth credentials are configured."
    endpoint="/api/stores"
    fields={[
      {key:"platform",label:"Platform (amazon, ebay, shopify, woocommerce, etsy)",required:true},
      {key:"store_name",label:"Store name",required:true}
    ]}
    columns={["id","platform","store_name","status"]}
  />;
}
