import DataWorkspace from "../../components/DataWorkspace";

export default function StoresPage(){
  return <DataWorkspace
    title="My Stores"
    subtitle="Manage store records. Marketplace syncing stays disabled until official OAuth credentials are configured."
    endpoint="/api/stores"
    fields={[
      {key:"platform",label:"Platform",type:"select",required:true,options:[{value:"amazon",label:"Amazon"},{value:"ebay",label:"eBay"},{value:"shopify",label:"Shopify"},{value:"woocommerce",label:"WooCommerce"},{value:"etsy",label:"Etsy"}]},
      {key:"store_name",label:"Store name",required:true}
    ]}
    columns={["id","platform","store_name","status"]}
  />;
}
