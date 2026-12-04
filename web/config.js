// Public settings only (no secrets). Fill the three values from the app stack outputs:
//   aws cloudformation describe-stacks --stack-name p5-helpdesk --query "Stacks[0].Outputs" --output table
window.HELPDESK_CONFIG = {
  apiBase: "https://REPLACE_API_ID.execute-api.eu-central-1.amazonaws.com/prod",   // output ApiUrl
  cognitoDomain: "https://p5-helpdesk-REPLACE_ACCOUNT_ID.auth.eu-central-1.amazoncognito.com", // output HostedUiDomain
  clientId: "REPLACE_CLIENT_ID",                                                   // output UserPoolClientId
};
