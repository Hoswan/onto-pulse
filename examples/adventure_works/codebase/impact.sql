SELECT DISTINCT i.incident_code, i.started_at, i.ended_at, a.signal,
       m.title AS broker, n.hostname, z.location, t.title AS topic,
       svc.title AS service_name, d.version, app.title AS system_name,
       operator.staff_code AS on_call, o.id AS order_id, o.customer_id
FROM incident i
JOIN alert_event a ON i.alert_event_id = a.id
JOIN middleware m ON a.middleware_id = m.id
JOIN compute_node n ON m.compute_node_id = n.id
JOIN compute_cluster c ON n.compute_cluster_id = c.id
JOIN zone z ON c.zone_id = z.id
JOIN duty_roster duty ON a.duty_roster_id = duty.id
JOIN employee operator ON duty.employee_id = operator.id
JOIN topic t ON t.middleware_id = m.id
JOIN order_sync s ON s.topic_id = t.id
JOIN deployment d ON s.deployment_id = d.id
JOIN app_service svc ON d.app_service_id = svc.id
JOIN application app ON svc.application_id = app.id AND i.application_id = app.id
JOIN sales_order o ON s.sales_order_id = o.id
WHERE s.result = 'delayed' AND s.observed_at >= i.started_at AND s.observed_at < i.ended_at
  AND a.observed_at >= duty.starts_at AND a.observed_at < duty.ends_at
